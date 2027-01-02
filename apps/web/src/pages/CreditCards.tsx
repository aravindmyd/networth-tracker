import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import './CreditCardsPolish.css';
import {
  api,
  errorMessage,
  type Asset,
  type CreditCard,
  type CreditCardBill,
  type CreditCardBillSplitInput,
  type CreditCardBillStatus,
  type CreditCardCreateInput,
  type CreditCardStatus,
  type CreditCardUpdateInput,
  type Owner,
} from '../api';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import {
  IconCalendar,
  IconCheck,
  IconChevronLeft,
  IconChevronRight,
  IconColumns,
  IconCreditCard,
  IconEdit,
  IconEye,
  IconEyeOff,
  IconLock,
  IconPlus,
  IconTrash,
  IconTrendingUp,
  IconWallet,
} from '../components/icons';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Meter,
  Notice,
  PageHead,
  Sheet,
  StatCard,
  Tabs,
  type MenuAction,
  type TabOption,
} from '../components/ui';
import {
  deletePermanentlyActionLabel,
  deletePermanentlyTitle,
} from '../copy';
import {
  BILL_SORT_OPTIONS,
  CARD_OPTIONAL_COLUMNS,
  CARD_SORT_OPTIONS,
  CREDIT_CARD_ISSUERS,
  DEFAULT_CARD_COLUMN_VISIBILITY,
  MONTH_NAMES,
  OTHER_ISSUER_OPTION,
  OTHER_PAID_VIA_OPTION,
  billDueUrgency,
  billSortFromOption,
  billSortOptionValue,
  billStatusLabel,
  billUnpaidPaise,
  billingYearOptions,
  cardAccessibleName,
  cardDisplayName,
  cardHasFeeWaiver,
  cardHistoryBills,
  cardSortFromOption,
  cardSortOptionValue,
  cardSpendingStats,
  cardStatusDisplayLabel,
  carryOverUnpaidBills,
  computeOwnPocketPaise,
  creditCardUtilization,
  defaultBillDates,
  defaultCardOwner,
  formatUtilization,
  isCardVisibleInMonth,
  isPresetIssuer,
  loadCardColumnVisibility,
  loadDefaultCreditCardId,
  paidViaAppOptions,
  parseDefaultCreditCardId,
  renewalMonthLabel,
  resolveDefaultCreditCardId,
  saveCardColumnVisibility,
  saveDefaultCreditCardId,
  setBillingMonthPart,
  shiftMonth,
  sortCreditCardBillRows,
  sortCreditCards,
  toggleSort,
  unpaidBillTotals,
  utilizationTone,
  type BillSortKey,
  type CardColumnVisibility,
  type CardSortKey,
  type CreditCardBillRow,
  type OptionalCardColumnKey,
  type SortState,
} from '../creditCards';
import {
  currentMonthKolkata,
  formatInr,
  formatInrSummary,
  formatMonth,
  formatMonthShort,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
  todayKolkata,
} from '../format';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import { useAuth } from '../auth';
import { useOwnerFilter } from '../ownerFilter';
import { tableColumnClass } from '../tableLayout';
import { useApi } from '../useApi';

type CreditCardsTab = 'bills' | 'cards' | 'waivers' | 'closed';

type BillRow = CreditCardBillRow & { carryOver?: boolean };

function isBankAsset(asset: Asset): boolean {
  return asset.category === 'cash' || asset.category === 'bank';
}

function dueBadge(
  bill: CreditCardBill,
): { text: string; overdue: boolean; urgent: boolean } | null {
  const urgency = billDueUrgency(bill);
  if (!urgency.label) return null;
  return { text: urgency.label, overdue: urgency.overdue, urgent: urgency.urgent };
}

function billStatusPillClass(status: string, overdue: boolean): string {
  if (status === 'paid') return 'status-pill status-active';
  if (overdue) return 'status-pill status-overdue';
  if (status === 'partial') return 'status-pill status-partial';
  return 'status-pill status-muted';
}

function SortableHeader<K extends string>({
  label,
  column,
  sort,
  align = 'text',
  onSort,
}: {
  label: string;
  column: K;
  sort: SortState<K> | null;
  align?: 'text' | 'num';
  onSort: (key: K) => void;
}) {
  const active = sort?.key === column;
  const ariaSort = active
    ? sort.direction === 'asc'
      ? 'ascending'
      : 'descending'
    : 'none';
  return (
    <th className={tableColumnClass(align)} aria-sort={ariaSort}>
      <button
        type="button"
        className={`sort-header-btn${active ? ' is-active' : ''}`}
        onClick={() => onSort(column)}
      >
        <span>{label}</span>
        <span className="sort-indicator" aria-hidden="true">
          {active ? (sort.direction === 'asc' ? '▲' : '▼') : '↕'}
        </span>
      </button>
    </th>
  );
}

function CardNameButton({
  card,
  onOpen,
}: {
  card: CreditCard;
  onOpen: (card: CreditCard) => void;
}) {
  const accessibleName = cardAccessibleName(card);
  return (
    <button
      type="button"
      className="cc-card-name-btn"
      data-cc-stats-card-id={card.id}
      aria-haspopup="dialog"
      aria-label={accessibleName}
      title={`View spending stats for ${accessibleName}`}
      onClick={() => onOpen(card)}
    >
      {cardDisplayName(card)}
    </button>
  );
}

function CardNameControl({
  card,
  onOpen,
}: {
  card: CreditCard;
  onOpen: (card: CreditCard) => void;
}) {
  return <CardNameButton card={card} onOpen={onOpen} />;
}

function useIsMobileViewport(): boolean {
  const [isMobile, setIsMobile] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.matchMedia('(max-width: 768px)').matches : false,
  );
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const mq = window.matchMedia('(max-width: 768px)');
    const onChange = (event: MediaQueryListEvent) => setIsMobile(event.matches);
    setIsMobile(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return isMobile;
}

function CardEditButton({
  card,
  onEdit,
}: {
  card: CreditCard;
  onEdit: (card: CreditCard) => void;
}) {
  const accessibleName = cardAccessibleName(card);
  return (
    <button
      type="button"
      className="btn-outline btn-sm cc-edit-card-btn"
      data-cc-edit-card-id={card.id}
      aria-label={`Edit card ${accessibleName}`}
      title={`Edit card ${accessibleName}`}
      onClick={() => onEdit(card)}
    >
      <IconEdit size={15} /> Edit card
    </button>
  );
}

function ConfirmDialog({
  title,
  onCancel,
  busy,
  returnFocusRef,
  danger = false,
  error,
  children,
}: {
  title: string;
  onCancel: () => void;
  busy: boolean;
  returnFocusRef: RefObject<HTMLElement | null>;
  danger?: boolean;
  error?: string | null;
  children: ReactNode;
}) {
  return (
    <Sheet
      open
      title={title}
      onClose={onCancel}
      busy={busy}
      returnFocusRef={returnFocusRef}
      initialFocus="heading"
      className={`confirm-dialog${danger ? ' confirm-dialog-danger' : ''}`}
    >
      {error && <ErrorNote message={error} />}
      {children}
    </Sheet>
  );
}

export default function CreditCardsPage() {
  const { user } = useAuth();
  const { owners, defaultOwnerName } = useOwnerFilter();
  const isMobile = useIsMobileViewport();
  const [tab, setTab] = useState<CreditCardsTab>('bills');
  const [billingMonth, setBillingMonth] = useState<string>(() => currentMonthKolkata());
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [billSort, setBillSort] = useState<SortState<BillSortKey> | null>(null);
  const [cardSort, setCardSort] = useState<SortState<CardSortKey> | null>(null);
  const [statsCardId, setStatsCardId] = useState<number | null>(null);

  const [showAddCard, setShowAddCard] = useState(false);
  const [editingCard, setEditingCard] = useState<CreditCard | null>(null);
  const [billEditorTarget, setBillEditorTarget] = useState<{
    card: CreditCard;
    bill: CreditCardBill | null;
  } | null>(null);
  const [payTarget, setPayTarget] = useState<{
    card: CreditCard;
    bill: CreditCardBill;
  } | null>(null);

  const [confirmDeleteCard, setConfirmDeleteCard] = useState<CreditCard | null>(null);
  const [confirmCloseCard, setConfirmCloseCard] = useState<CreditCard | null>(null);
  const [confirmDeleteBill, setConfirmDeleteBill] = useState<{
    card: CreditCard;
    bill: CreditCardBill;
  } | null>(null);

  // Transient reveal state: never pre-fetched, logged, or persisted to storage.
  const [revealedPasswords, setRevealedPasswords] = useState<Record<number, string | null>>({});
  const [revealingCardId, setRevealingCardId] = useState<number | null>(null);
  const [showAllPasswords, setShowAllPasswords] = useState(false);
  const [revealingAllPasswords, setRevealingAllPasswords] = useState(false);
  const revealSeqRef = useRef(0);
  const revealAllSeqRef = useRef(0);

  // Persisted optional column visibility for the All cards desktop table.
  const [visibleColumns, setVisibleColumns] = useState<CardColumnVisibility>(() =>
    loadCardColumnVisibility(),
  );
  // Persisted default active credit card pre-selected in Add expense.
  const [defaultCardId, setDefaultCardId] = useState<number | null>(() =>
    loadDefaultCreditCardId(),
  );
  const [columnsMenuOpen, setColumnsMenuOpen] = useState(false);
  const columnsMenuRef = useRef<HTMLDivElement>(null);
  const columnsButtonRef = useRef<HTMLButtonElement>(null);
  const columnsPanelId = useId();

  const addButtonRef = useRef<HTMLButtonElement>(null);
  const monthSelectRef = useRef<HTMLSelectElement>(null);
  const confirmTriggerRef = useRef<HTMLElement | null>(null);
  const editCardFromWaiverRef = useRef(false);
  const editCardFromStatsRef = useRef(false);
  const pendingCardEditFocusRef = useRef<{
    cardId: number;
    origin: 'card' | 'waiver' | 'stats';
    waitForReload: boolean;
    baselineCards: CreditCard[] | null;
  } | null>(null);
  const pendingStatsFocusRef = useRef<{ cardId: number; month: string } | null>(null);
  const pendingRemovedRowFocusRef = useRef<'cards' | 'bills' | null>(null);

  function clearRevealedPassword() {
    revealSeqRef.current += 1;
    revealAllSeqRef.current += 1;
    setRevealedPasswords({});
    setRevealingCardId(null);
    setShowAllPasswords(false);
    setRevealingAllPasswords(false);
  }

  function hideSinglePassword(cardId: number) {
    setRevealedPasswords((current) => {
      if (!(cardId in current)) return current;
      const next = { ...current };
      delete next[cardId];
      if (Object.keys(next).length === 0) {
        setShowAllPasswords(false);
      }
      return next;
    });
  }

  function toggleCardColumn(key: OptionalCardColumnKey) {
    setVisibleColumns((current) => {
      const next = { ...current, [key]: !current[key] };
      saveCardColumnVisibility(next);
      return next;
    });
  }

  function resetCardColumns() {
    const next = { ...DEFAULT_CARD_COLUMN_VISIBILITY };
    setVisibleColumns(next);
    saveCardColumnVisibility(next);
  }

  useEffect(() => {
    if (!columnsMenuOpen) return;
    function handlePointerDown(event: MouseEvent) {
      if (
        columnsMenuRef.current &&
        event.target instanceof Node &&
        !columnsMenuRef.current.contains(event.target)
      ) {
        setColumnsMenuOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setColumnsMenuOpen(false);
        columnsButtonRef.current?.focus();
      }
    }
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [columnsMenuOpen]);

  const {
    data: cards,
    loading: cardsLoading,
    error: cardsError,
    reload: reloadCards,
  } = useApi(() => api.listCreditCards(), []);

  const {
    data: allBills,
    loading: billsLoading,
    error: billsError,
    reload: reloadBills,
  } = useApi(() => api.listCreditCardBills(), []);

  const { data: assets } = useApi(() => api.listAssets('active'), []);

  const bankAssets = useMemo(() => (assets ?? []).filter(isBankAsset), [assets]);

  // Clear revealed statement passwords on unmount or tab change.
  useEffect(() => {
    clearRevealedPassword();
    setColumnsMenuOpen(false);
    pendingCardEditFocusRef.current = null;
  }, [tab]);

  useEffect(() => {
    return () => {
      revealSeqRef.current += 1;
      revealAllSeqRef.current += 1;
      setRevealedPasswords({});
    };
  }, []);

  const activeCards = useMemo(
    () => (cards ?? []).filter((card) => card.status === 'active'),
    [cards],
  );
  const resolvedDefaultCardId = useMemo(
    () => resolveDefaultCreditCardId(cards ?? [], defaultCardId),
    [cards, defaultCardId],
  );

  // Clear stale saved default card when loaded cards show it was closed or deleted.
  useEffect(() => {
    if (cards === null || defaultCardId === null) return;
    if (resolvedDefaultCardId === null) {
      setDefaultCardId(null);
      saveDefaultCreditCardId(null);
    }
  }, [cards, defaultCardId, resolvedDefaultCardId]);

  function handleDefaultCardChange(rawValue: string) {
    const nextId = rawValue ? parseDefaultCreditCardId(rawValue) : null;
    setDefaultCardId(nextId);
    saveDefaultCreditCardId(nextId);
    setActionError(null);
    if (nextId !== null) {
      const card = activeCards.find((item) => item.id === nextId);
      setNotice(card ? `${card.name} set as default credit card.` : 'Default credit card updated.');
    } else {
      setNotice('Default credit card cleared.');
    }
  }
  const cardsWithPassword = useMemo(
    () => activeCards.filter((card) => card.has_statement_password),
    [activeCards],
  );
  const hasAnyHiddenColumn = CARD_OPTIONAL_COLUMNS.some(
    (column) => !visibleColumns[column.key],
  );
  const visibleColumnCount = CARD_OPTIONAL_COLUMNS.filter(
    (column) => visibleColumns[column.key],
  ).length;
  const closedCards = useMemo(
    () => (cards ?? []).filter((card) => card.status === 'closed'),
    [cards],
  );
  const monthCards = useMemo(
    () => (cards ?? []).filter((card) => isCardVisibleInMonth(card, billingMonth)),
    [cards, billingMonth],
  );
  const cardsById = useMemo(() => {
    const map = new Map<number, CreditCard>();
    for (const card of cards ?? []) map.set(card.id, card);
    return map;
  }, [cards]);

  const monthBills = useMemo(
    () => (allBills ?? []).filter((bill) => bill.billing_month === billingMonth),
    [allBills, billingMonth],
  );
  const paidViaOptions = useMemo(
    () => paidViaAppOptions(allBills ?? []),
    [allBills],
  );
  const visibleMonthBills = useMemo(
    () =>
      monthBills.filter((bill) => {
        const card = cardsById.get(bill.credit_card_id);
        return card ? isCardVisibleInMonth(card, billingMonth) : false;
      }),
    [monthBills, cardsById, billingMonth],
  );
  const monthBillsByCardId = useMemo(() => {
    const map = new Map<number, CreditCardBill>();
    for (const bill of monthBills) map.set(bill.credit_card_id, bill);
    return map;
  }, [monthBills]);

  const carryOverBills = useMemo(
    () => carryOverUnpaidBills(allBills ?? [], cards ?? [], billingMonth),
    [allBills, cards, billingMonth],
  );

  const billRows = useMemo<BillRow[]>(() => {
    const rows: BillRow[] = [];
    for (const bill of carryOverBills) {
      const card = cardsById.get(bill.credit_card_id);
      if (card) rows.push({ card, bill, carryOver: true });
    }
    const seenCardIds = new Set<number>();
    for (const card of monthCards) {
      seenCardIds.add(card.id);
      rows.push({ card, bill: monthBillsByCardId.get(card.id) ?? null });
    }
    for (const bill of visibleMonthBills) {
      if (seenCardIds.has(bill.credit_card_id)) continue;
      const card = cardsById.get(bill.credit_card_id);
      if (card) rows.push({ card, bill });
    }
    return rows;
  }, [monthCards, carryOverBills, visibleMonthBills, monthBillsByCardId, cardsById]);

  const carryOverRows = useMemo(
    () => billRows.filter((row) => row.carryOver),
    [billRows],
  );

  const sortedBillRows = useMemo(
    () => sortCreditCardBillRows(billRows, billSort, billingMonth),
    [billRows, billSort, billingMonth],
  );
  const sortedActiveCards = useMemo(
    () => sortCreditCards(activeCards, cardSort),
    [activeCards, cardSort],
  );
  const statsCard = statsCardId !== null ? cardsById.get(statsCardId) ?? null : null;

  const selectedYear = billingMonth.slice(0, 4);
  const ytdSpendByCard = useMemo(() => {
    const map = new Map<number, number>();
    for (const bill of allBills ?? []) {
      if (!bill.billing_month.startsWith(selectedYear)) continue;
      if (bill.billing_month > billingMonth) continue;
      map.set(
        bill.credit_card_id,
        (map.get(bill.credit_card_id) ?? 0) + bill.statement_amount_paise,
      );
    }
    return map;
  }, [allBills, selectedYear]);

  const waiverCards = useMemo(
    () => activeCards.filter(cardHasFeeWaiver),
    [activeCards],
  );

  // "View month" in the stats modal closes the modal and may unmount the row
  // that originally opened it. Restore focus to the card's visible stats trigger
  // in the newly selected month; fall back to main content if none exists.
  useEffect(() => {
    const pending = pendingStatsFocusRef.current;
    if (!pending || statsCardId !== null || billingMonth !== pending.month) return;
    pendingStatsFocusRef.current = null;
    const candidates = Array.from(
      document.querySelectorAll<HTMLElement>(
        `[data-cc-stats-card-id="${pending.cardId}"]`,
      ),
    ).filter((element) => element.isConnected && element.getClientRects().length > 0);
    const target = candidates[0] ?? document.getElementById('main-content');
    target?.focus({ preventScroll: true });
  }, [billingMonth, statsCardId, billRows]);

  // Restore focus after any card editor closes. Saved edits wait for the
  // refreshed card list before choosing a visible target, because the row (and
  // its triggering control) can move tabs or disappear from Fee waivers once
  // the edit is reflected.
  useEffect(() => {
    const pending = pendingCardEditFocusRef.current;
    if (!pending || editingCard !== null) return;
    if (pending.waitForReload && pending.baselineCards === cards) return;
    const updated = cardsById.get(pending.cardId);
    if (!updated) return;
    const isVisible = (element: HTMLElement) =>
      element.isConnected && element.getClientRects().length > 0;
    const findVisible = (selector: string) =>
      Array.from(document.querySelectorAll<HTMLElement>(selector)).find(isVisible);
    if (pending.origin === 'waiver') {
      pendingCardEditFocusRef.current = null;
      addButtonRef.current?.focus({ preventScroll: true });
      return;
    }
    if (pending.origin === 'card') {
      const active = document.activeElement;
      if (
        active instanceof HTMLElement &&
        active.isConnected &&
        active !== document.body &&
        active !== document.documentElement &&
        active.id !== 'main-content' &&
        active.getClientRects().length > 0 &&
        !active.closest('[role="dialog"]')
      ) {
        pendingCardEditFocusRef.current = null;
        return;
      }
    }
    pendingCardEditFocusRef.current = null;
    const statsTrigger = findVisible(`[data-cc-stats-card-id="${pending.cardId}"]`);
    const editTrigger = findVisible(`[data-cc-edit-card-id="${pending.cardId}"]`);
    const target =
      statsTrigger ??
      editTrigger ??
      addButtonRef.current ??
      document.getElementById('main-content');
    target?.focus({ preventScroll: true });
  }, [cards, cardsById, editingCard]);

  // When closing/deleting a row removes the element that originally opened the
  // confirmation, the modal briefly restores focus to the old trigger and the
  // refreshed list then unmounts it. Move focus to main content once the list
  // updates instead of leaving it on <body>.
  useEffect(() => {
    if (pendingRemovedRowFocusRef.current !== 'cards') return;
    pendingRemovedRowFocusRef.current = null;
    const active = document.activeElement;
    if (
      active instanceof HTMLElement &&
      active.isConnected &&
      active !== document.body &&
      active.getClientRects().length > 0
    ) {
      return;
    }
    document.getElementById('main-content')?.focus({ preventScroll: true });
  }, [cardsById]);

  useEffect(() => {
    if (pendingRemovedRowFocusRef.current !== 'bills') return;
    pendingRemovedRowFocusRef.current = null;
    const active = document.activeElement;
    if (
      active instanceof HTMLElement &&
      active.isConnected &&
      active !== document.body &&
      active.getClientRects().length > 0
    ) {
      return;
    }
    document.getElementById('main-content')?.focus({ preventScroll: true });
  }, [allBills]);

  // Summary metrics. Unpaid bills and pending count include carried-over bills
  // from earlier billing months, and utilization covers all outstanding balances
  // on active cards up to the selected month.
  const { unpaidTotalPaise: unpaidBillsTotal, pendingCount: pendingBillsCount } = useMemo(
    () => unpaidBillTotals(billRows),
    [billRows],
  );
  const { unpaidTotalPaise: carryOverTotalPaise } = useMemo(
    () => unpaidBillTotals(carryOverRows),
    [carryOverRows],
  );
  const ownPocketTotal = visibleMonthBills.reduce((sum, bill) => sum + bill.own_pocket_paise, 0);
  const utilization = useMemo(
    () => creditCardUtilization(cards ?? [], allBills ?? [], billingMonth),
    [cards, allBills, billingMonth],
  );
  const totalLimitPaise = utilization.totalLimitPaise;
  const overallUtilPct = utilization.pct;
  const overallUtilTone = utilizationTone(overallUtilPct);

  const loading = (cardsLoading && !cards) || (billsLoading && !allBills);
  const loadError = cardsError ?? billsError;
  const hasCards = (cards ?? []).length > 0;
  const carryOverMonthLabels = useMemo(
    () =>
      Array.from(
        new Set(
          carryOverRows
            .map((row) => row.bill?.billing_month)
            .filter((month): month is string => Boolean(month)),
        ),
      )
        .sort((a, b) => b.localeCompare(a))
        .map(formatMonthShort)
        .join(', '),
    [carryOverRows],
  );

  function reloadAll() {
    reloadCards();
    reloadBills();
  }

  function handleBillSort(key: BillSortKey) {
    setBillSort((current) => toggleSort(current, key));
  }

  function handleCardSort(key: CardSortKey) {
    setCardSort((current) => toggleSort(current, key));
  }

  function openCardStats(card: CreditCard) {
    setActionError(null);
    setStatsCardId(card.id);
  }

  function clearFeedback() {
    setNotice(null);
    setActionError(null);
  }

  function openCardEditor(
    card: CreditCard,
    options: { fromWaivers?: boolean; fromStats?: boolean } = {},
  ) {
    clearFeedback();
    clearRevealedPassword();
    pendingCardEditFocusRef.current = null;
    editCardFromWaiverRef.current = Boolean(options.fromWaivers);
    editCardFromStatsRef.current = Boolean(options.fromStats);
    setEditingCard(card);
  }

  function openCardEditorFromStats(card: CreditCard) {
    setStatsCardId(null);
    openCardEditor(card, { fromStats: true });
  }

  function captureTrigger() {
    confirmTriggerRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
  }

  async function handleRevealPassword(card: CreditCard) {
    if (card.id in revealedPasswords) {
      hideSinglePassword(card.id);
      return;
    }
    if (revealingCardId !== null || revealingAllPasswords) return;
    const seq = revealSeqRef.current + 1;
    revealSeqRef.current = seq;
    setRevealingCardId(card.id);
    setActionError(null);
    try {
      const result = await api.revealStatementPassword(card.id);
      if (revealSeqRef.current !== seq) return;
      setRevealedPasswords((current) => ({
        ...current,
        [card.id]: result.statement_password ?? null,
      }));
    } catch (err) {
      if (revealSeqRef.current !== seq) return;
      setActionError(errorMessage(err));
    } finally {
      if (revealSeqRef.current === seq) {
        setRevealingCardId(null);
      }
    }
  }

  async function handleToggleAllPasswords() {
    if (showAllPasswords) {
      clearRevealedPassword();
      return;
    }
    if (revealingAllPasswords || cardsWithPassword.length === 0) return;
    if (!visibleColumns.pdfPassword) {
      const nextCols = { ...visibleColumns, pdfPassword: true };
      setVisibleColumns(nextCols);
      saveCardColumnVisibility(nextCols);
    }
    const seq = revealAllSeqRef.current + 1;
    revealAllSeqRef.current = seq;
    revealSeqRef.current += 1;
    setRevealingCardId(null);
    setShowAllPasswords(true);
    setRevealingAllPasswords(true);
    setActionError(null);
    try {
      const results = await Promise.allSettled(
        cardsWithPassword.map(async (card) => {
          const result = await api.revealStatementPassword(card.id);
          return { cardId: card.id, value: result.statement_password ?? null };
        }),
      );
      if (revealAllSeqRef.current !== seq) return;
      const next: Record<number, string | null> = {};
      let firstError: string | null = null;
      for (const outcome of results) {
        if (outcome.status === 'fulfilled') {
          next[outcome.value.cardId] = outcome.value.value;
        } else if (firstError === null) {
          firstError = errorMessage(outcome.reason);
        }
      }
      setRevealedPasswords(next);
      if (firstError !== null) {
        setActionError(firstError);
        if (Object.keys(next).length === 0) {
          setShowAllPasswords(false);
        }
      }
    } finally {
      if (revealAllSeqRef.current === seq) {
        setRevealingAllPasswords(false);
      }
    }
  }

  async function handleToggleSplit(bill: CreditCardBill, splitId: number, current: boolean) {
    const key = `split-${splitId}`;
    if (busyKey !== null) return;
    setBusyKey(key);
    clearFeedback();
    try {
      await api.toggleCreditCardBillSplit(bill.id, splitId, !current);
      setNotice(!current ? 'Split marked as reimbursed.' : 'Split marked as pending.');
      reloadBills();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleConfirmDeleteCard(card: CreditCard) {
    if (busyKey !== null) return;
    setBusyKey(`del-card-${card.id}`);
    clearFeedback();
    try {
      await api.deleteCreditCard(card.id);
      if (defaultCardId === card.id) {
        setDefaultCardId(null);
        saveDefaultCreditCardId(null);
      }
      pendingRemovedRowFocusRef.current = 'cards';
      setConfirmDeleteCard(null);
      clearRevealedPassword();
      setNotice(`${card.name} deleted permanently.`);
      reloadAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleToggleCardStatus(card: CreditCard, nextStatus: CreditCardStatus) {
    if (busyKey !== null) return;
    setBusyKey(`status-card-${card.id}`);
    clearFeedback();
    try {
      await api.updateCreditCard(card.id, { status: nextStatus });
      if (nextStatus === 'closed' && defaultCardId === card.id) {
        setDefaultCardId(null);
        saveDefaultCreditCardId(null);
      }
      pendingRemovedRowFocusRef.current = 'cards';
      setConfirmCloseCard(null);
      clearRevealedPassword();
      setNotice(
        nextStatus === 'closed' ? `${card.name} moved to Closed.` : `${card.name} reopened.`,
      );
      reloadAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleConfirmDeleteBill(card: CreditCard, bill: CreditCardBill) {
    if (busyKey !== null) return;
    setBusyKey(`del-bill-${bill.id}`);
    clearFeedback();
    try {
      await api.deleteCreditCardBill(bill.id);
      pendingRemovedRowFocusRef.current = 'bills';
      setConfirmDeleteBill(null);
      setNotice(`Bill for ${card.name} (${formatMonth(bill.billing_month)}) deleted permanently.`);
      reloadBills();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  function cardRowActions(card: CreditCard): MenuAction[] {
    const bill = monthBillsByCardId.get(card.id) ?? null;
    const actions: MenuAction[] = [
      {
        label: 'View stats',
        icon: <IconTrendingUp size={16} />,
        onSelect: () => openCardStats(card),
      },
      {
        label: 'Edit card',
        icon: <IconEdit size={16} />,
        onSelect: () => openCardEditor(card),
      },
    ];
    if (card.status === 'active') {
      if (card.has_statement_password) {
        const isRevealed = card.id in revealedPasswords;
        actions.push({
          label: isRevealed ? 'Hide PDF password' : 'Reveal PDF password',
          icon: isRevealed ? <IconEyeOff size={16} /> : <IconEye size={16} />,
          onSelect: () => {
            if (!isRevealed && !visibleColumns.pdfPassword) {
              const nextCols = { ...visibleColumns, pdfPassword: true };
              setVisibleColumns(nextCols);
              saveCardColumnVisibility(nextCols);
            }
            void handleRevealPassword(card);
          },
        });
      }
      actions.push({
        label: bill ? 'Edit bill' : 'Enter bill',
        icon: <IconCalendar size={16} />,
        onSelect: () => {
          clearFeedback();
          setBillEditorTarget({ card, bill });
        },
      });
      actions.push({
        label: 'Close card',
        icon: <IconLock size={16} />,
        onSelect: () => {
          captureTrigger();
          clearFeedback();
          setConfirmCloseCard(card);
        },
      });
    } else {
      actions.push({
        label: 'Reopen card',
        icon: <IconCheck size={16} />,
        onSelect: () => void handleToggleCardStatus(card, 'active'),
      });
    }
    actions.push({
      label: 'Delete card',
      icon: <IconTrash size={16} />,
      danger: true,
      onSelect: () => {
        captureTrigger();
        clearFeedback();
        setConfirmDeleteCard(card);
      },
    });
    return actions;
  }

  function billRowActions(card: CreditCard, bill: CreditCardBill | null): MenuAction[] {
    const actions: MenuAction[] = [
      {
        label: 'View stats',
        icon: <IconTrendingUp size={16} />,
        onSelect: () => openCardStats(card),
      },
      {
        label: bill ? 'Edit bill' : 'Enter bill',
        icon: <IconEdit size={16} />,
        onSelect: () => {
          clearFeedback();
          setBillEditorTarget({ card, bill });
        },
      },
      {
        label: 'Edit card',
        icon: <IconCreditCard size={16} />,
        onSelect: () => openCardEditor(card),
      },
    ];
    if (bill) {
      actions.push({
        label: 'Delete bill',
        icon: <IconTrash size={16} />,
        danger: true,
        onSelect: () => {
          captureTrigger();
          clearFeedback();
          setConfirmDeleteBill({ card, bill });
        },
      });
    }
    return actions;
  }

  const tabOptions: TabOption<CreditCardsTab>[] = [
    {
      value: 'bills',
      label: isMobile
        ? `Bills (${pendingBillsCount})`
        : `Bills due (${pendingBillsCount})`,
    },
    {
      value: 'cards',
      label: isMobile
        ? `Cards (${activeCards.length})`
        : `All cards (${activeCards.length})`,
    },
    {
      value: 'waivers',
      label: isMobile
        ? `Waivers (${waiverCards.length})`
        : `Fee waivers (${waiverCards.length})`,
    },
    { value: 'closed', label: `Closed (${closedCards.length})` },
  ];

  const currentMonth = currentMonthKolkata();
  const isCurrentMonth = billingMonth === currentMonth;
  const selectedMonthPart = billingMonth.slice(5, 7);
  const yearOptions = useMemo(
    () => billingYearOptions(currentMonth, billingMonth, allBills ?? []),
    [allBills, billingMonth, currentMonth],
  );

  const subtitleParts = cards
    ? [
        `${activeCards.length} active ${activeCards.length === 1 ? 'card' : 'cards'}`,
        formatMonth(billingMonth),
      ]
    : [formatMonth(billingMonth)];

  return (
    <div className="page credit-cards-page">
      <PageHead
        title="Credit cards"
        sub={subtitleParts.join(' · ')}
        actions={
          <div className="cc-header-actions">
            <div className="cc-month-controls" role="group" aria-label="Billing month">
              <div className="cc-month-stepper-bar">
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Previous month"
                  onClick={() => setBillingMonth((current) => shiftMonth(current, -1))}
                >
                  <IconChevronLeft size={16} />
                </button>
                <label className="sr-only" htmlFor="cc-month-select">
                  Billing month
                </label>
                <select
                  ref={monthSelectRef}
                  id="cc-month-select"
                  className="input cc-month-select"
                  aria-label="Billing month"
                  value={selectedMonthPart}
                  onChange={(event) => {
                    const next = setBillingMonthPart(
                      billingMonth,
                      'month',
                      event.target.value,
                    );
                    if (next !== billingMonth) {
                      setBillingMonth(next);
                    }
                  }}
                >
                  {MONTH_NAMES.map((name, index) => {
                    const value = String(index + 1).padStart(2, '0');
                    return (
                      <option key={value} value={value}>
                        {name}
                      </option>
                    );
                  })}
                </select>
                <label className="sr-only" htmlFor="cc-year-select">
                  Billing year
                </label>
                <select
                  id="cc-year-select"
                  className="input cc-year-select fig"
                  aria-label="Billing year"
                  value={selectedYear}
                  onChange={(event) => {
                    const next = setBillingMonthPart(
                      billingMonth,
                      'year',
                      event.target.value,
                    );
                    if (next !== billingMonth) {
                      setBillingMonth(next);
                    }
                  }}
                >
                  {yearOptions.map((year) => (
                    <option key={year} value={String(year)}>
                      {year}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Next month"
                  onClick={() => setBillingMonth((current) => shiftMonth(current, 1))}
                >
                  <IconChevronRight size={16} />
                </button>
                <span className="sr-only" aria-live="polite">
                  {formatMonth(billingMonth)}
                </span>
              </div>
              {!isCurrentMonth && (
                <button
                  type="button"
                  className="btn-outline btn-sm cc-current-month-btn"
                  onClick={() => {
                    setBillingMonth(currentMonth);
                    monthSelectRef.current?.focus();
                  }}
                >
                  Current month
                </button>
              )}
            </div>
            <button
              ref={addButtonRef}
              type="button"
              className="btn"
              onClick={() => {
                clearFeedback();
                clearRevealedPassword();
                setShowAddCard(true);
              }}
            >
              <IconPlus size={16} /> Add card
            </button>
          </div>
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && !confirmDeleteCard && !confirmCloseCard && !confirmDeleteBill && (
        <ErrorNote message={actionError} />
      )}

      {confirmDeleteCard && (
        <ConfirmDialog
          title={deletePermanentlyTitle(confirmDeleteCard.name)}
          onCancel={() => {
            setActionError(null);
            setConfirmDeleteCard(null);
          }}
          busy={busyKey !== null}
          returnFocusRef={confirmTriggerRef}
          danger
          error={actionError}
        >
          <p className="panel-intro">
            This permanently deletes this card and all monthly bills and splits recorded for it.
            This cannot be undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void handleConfirmDeleteCard(confirmDeleteCard)}
              disabled={busyKey !== null}
            >
              {busyKey === `del-card-${confirmDeleteCard.id}`
                ? 'Deleting…'
                : deletePermanentlyActionLabel('card')}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setActionError(null);
                setConfirmDeleteCard(null);
              }}
              disabled={busyKey !== null}
            >
              Cancel
            </button>
          </div>
        </ConfirmDialog>
      )}

      {confirmCloseCard && (
        <ConfirmDialog
          title={`Close ${confirmCloseCard.name}?`}
          onCancel={() => {
            setActionError(null);
            setConfirmCloseCard(null);
          }}
          busy={busyKey !== null}
          returnFocusRef={confirmTriggerRef}
          error={actionError}
        >
          <p className="panel-intro">
            Closed cards move to the Closed tab and are excluded from total credit limit and
            future monthly prompts. Past bills remain intact.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void handleToggleCardStatus(confirmCloseCard, 'closed')}
              disabled={busyKey !== null}
            >
              {busyKey === `status-card-${confirmCloseCard.id}` ? 'Closing…' : 'Close card'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setActionError(null);
                setConfirmCloseCard(null);
              }}
              disabled={busyKey !== null}
            >
              Cancel
            </button>
          </div>
        </ConfirmDialog>
      )}

      {confirmDeleteBill && (
        <ConfirmDialog
          title={deletePermanentlyTitle(
            `${confirmDeleteBill.card.name} bill (${formatMonth(confirmDeleteBill.bill.billing_month)})`,
          )}
          onCancel={() => {
            setActionError(null);
            setConfirmDeleteBill(null);
          }}
          busy={busyKey !== null}
          returnFocusRef={confirmTriggerRef}
          danger
          error={actionError}
        >
          <p className="panel-intro">
            This permanently deletes this monthly bill and its splits. This cannot be undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() =>
                void handleConfirmDeleteBill(confirmDeleteBill.card, confirmDeleteBill.bill)
              }
              disabled={busyKey !== null}
            >
              {busyKey === `del-bill-${confirmDeleteBill.bill.id}`
                ? 'Deleting…'
                : deletePermanentlyActionLabel('bill')}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => {
                setActionError(null);
                setConfirmDeleteBill(null);
              }}
              disabled={busyKey !== null}
            >
              Cancel
            </button>
          </div>
        </ConfirmDialog>
      )}

      {loading ? (
        <Loading label="Loading credit cards…" />
      ) : loadError ? (
        <ErrorBlock message={loadError} onRetry={reloadAll} />
      ) : !hasCards ? (
        <section className="card empty-card">
          <EmptyState
            title="No credit cards yet"
            action={{
              label: 'Add card',
              onClick: () => {
                clearFeedback();
                clearRevealedPassword();
                setShowAddCard(true);
              },
            }}
          >
            Add a credit card to track monthly statements, bill splits, due dates and annual
            fee waivers.
          </EmptyState>
        </section>
      ) : (
        <>
          <div
            className="summary-cards summary-cards-4 cc-summary"
            role="group"
            aria-label="Credit card summary"
          >
            <StatCard
              label="Unpaid bills"
              value={formatInrSummary(unpaidBillsTotal)}
              hint={
                pendingBillsCount === 0
                  ? 'No unpaid bills'
                  : `${pendingBillsCount} ${pendingBillsCount === 1 ? 'bill' : 'bills'} pending${
                      carryOverRows.length > 0
                        ? ` · ${carryOverRows.length} carried over`
                        : ''
                    }`
              }
              icon={<IconCalendar size={20} />}
              tone={unpaidBillsTotal > 0 ? 'red' : 'blue'}
              hintTone={unpaidBillsTotal > 0 ? 'negative' : 'muted'}
            />
            <StatCard
              label="Own pocket"
              value={formatInrSummary(ownPocketTotal)}
              hint={`Household share for ${formatMonth(billingMonth)}`}
              icon={<IconWallet size={20} />}
              tone="blue"
            />
            <StatCard
              label="Total limit"
              value={formatInrSummary(totalLimitPaise)}
              hint={`${activeCards.length} active ${activeCards.length === 1 ? 'card' : 'cards'}`}
              icon={<IconCreditCard size={20} />}
              tone="blue"
            />
            <StatCard
              label="Utilization"
              value={formatUtilization(overallUtilPct)}
              hint={`All outstanding · ${overallUtilTone.label}`}
              icon={<IconCheck size={20} />}
              tone={overallUtilTone.cardTone}
              hintTone={overallUtilTone.hintTone}
            />
          </div>

          {carryOverRows.length > 0 && (
            <div
              className="cc-carryover-notice"
              role="note"
              aria-label="Carried-over unpaid bills"
            >
              <div className="cc-carryover-text">
                <strong>
                  {formatInrSummary(carryOverTotalPaise)} unpaid from earlier months
                </strong>
                <span>
                  {carryOverRows.length}{' '}
                  {carryOverRows.length === 1 ? 'bill' : 'bills'} from{' '}
                  {carryOverMonthLabels} shown first in Bills due until paid.
                </span>
              </div>
              {tab !== 'bills' && (
                <button
                  type="button"
                  className="btn-outline btn-sm"
                  onClick={() => setTab('bills')}
                >
                  Review bills
                </button>
              )}
            </div>
          )}

          <Tabs
            label="Credit cards sections"
            value={tab}
            options={tabOptions}
            onChange={setTab}
            className="cc-tabs"
          />

          {tab === 'bills' && (
            <>
              {billRows.length === 0 ? (
                <section className="card empty-card">
                  <EmptyState title="No bills due">
                    No active cards or bills recorded for {formatMonth(billingMonth)}.
                  </EmptyState>
                </section>
              ) : (
                <>
                  <div className="cc-sort-toolbar desktop-only">
                    {billSort && (
                      <button
                        type="button"
                        className="btn-quiet btn-sm cc-clear-sort"
                        onClick={() => setBillSort(null)}
                      >
                        Clear sort
                      </button>
                    )}
                  </div>
                  <div className="cc-sort-toolbar cc-mobile-sort">
                    <label className="cc-sort-field" htmlFor="cc-bill-sort">
                      <span>Sort bills</span>
                      <div className="cc-sort-control">
                        <select
                          id="cc-bill-sort"
                          className="input"
                          value={billSortOptionValue(billSort)}
                          onChange={(event) =>
                            setBillSort(billSortFromOption(event.target.value))
                          }
                        >
                          {BILL_SORT_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="btn-outline btn-sm loans-sort-dir-btn cc-sort-dir-btn"
                          disabled={!billSort}
                          aria-label={
                            billSort
                              ? `Sort direction: ${billSort.direction === 'asc' ? 'ascending' : 'descending'}. Toggle direction.`
                              : 'Sort direction: default order. Choose a sort field to toggle direction.'
                          }
                          onClick={() => {
                            if (!billSort) return;
                            setBillSort({
                              ...billSort,
                              direction: billSort.direction === 'asc' ? 'desc' : 'asc',
                            });
                          }}
                        >
                          <span aria-hidden="true">
                            {billSort?.direction === 'desc' ? '▼' : '▲'}
                          </span>
                        </button>
                      </div>
                    </label>
                    {billSort && (
                      <button
                        type="button"
                        className="btn-quiet btn-sm cc-clear-sort"
                        onClick={() => setBillSort(null)}
                      >
                        Clear sort
                      </button>
                    )}
                  </div>
                  <div className="card desktop-only">
                    <div className="table-scroll in-card" tabIndex={0} role="region" aria-label="Monthly credit card bills">
                      <table className="data-table cc-bills-table">
                        <thead>
                          <tr>
                            <SortableHeader
                              label="Card"
                              column="card"
                              sort={billSort}
                              onSort={handleBillSort}
                            />
                            <SortableHeader
                              label="Due date"
                              column="due"
                              align="num"
                              sort={billSort}
                              onSort={handleBillSort}
                            />
                            <SortableHeader
                              label="Statement"
                              column="statement"
                              align="num"
                              sort={billSort}
                              onSort={handleBillSort}
                            />
                            <th className={tableColumnClass('text')}>Splits</th>
                            <th className={tableColumnClass('num')}>Own pocket</th>
                            <SortableHeader
                              label="Status"
                              column="status"
                              sort={billSort}
                              onSort={handleBillSort}
                            />
                            <th className={tableColumnClass('actions')}>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {sortedBillRows.map(({ card, bill, carryOver }) => {
                            const badge = bill ? dueBadge(bill) : null;
                            const unpaid = bill ? billUnpaidPaise(bill) : 0;
                            const canMarkPaid = Boolean(bill && unpaid > 0);
                            const defaultDates = defaultBillDates(card, billingMonth);
                            return (
                              <tr key={`${card.id}-${bill?.id ?? 'none'}`}>
                                <td>
                                  <div className="cell-title">
                                    <CardNameControl card={card} onOpen={openCardStats} />
                                  </div>
                                  {card.issuer && (
                                    <div className="cell-sub muted">{card.issuer}</div>
                                  )}
                                  {carryOver && bill && (
                                    <div className="cell-sub cc-carryover-tag">
                                      Carried over from {formatMonthShort(bill.billing_month)}
                                    </div>
                                  )}
                                </td>
                                <td className="num">
                                  {bill ? (
                                    <>
                                      <div className={badge?.urgent ? 'cc-due-urgent' : undefined}>
                                        {formatShortDate(bill.due_date)}
                                      </div>
                                      {badge && (
                                        <div
                                          className={`cell-sub${badge.urgent ? ' cc-due-urgent' : ' muted'}`}
                                        >
                                          {badge.text}
                                        </div>
                                      )}
                                    </>
                                  ) : (
                                    <>
                                      <div className="muted">
                                        {formatShortDate(defaultDates.dueDate)}
                                      </div>
                                      <div className="cell-sub muted">Estimated due</div>
                                    </>
                                  )}
                                </td>
                                <td className="num fig">
                                  {bill ? (
                                    <>
                                      <div>{formatInr(bill.statement_amount_paise)}</div>
                                      {bill.statement_date && (
                                        <div className="cell-sub muted">
                                          Stmt {formatShortDate(bill.statement_date)}
                                        </div>
                                      )}
                                      {bill.status === 'partial' && (
                                        <div className="cell-sub muted">
                                          Paid {formatInr(bill.paid_amount_paise)}
                                        </div>
                                      )}
                                    </>
                                  ) : (
                                    <span className="muted">-</span>
                                  )}
                                </td>
                                <td>
                                  {bill && bill.splits.length > 0 ? (
                                    <div className="cc-splits-list">
                                      {bill.splits.map((split) => (
                                        <button
                                          key={split.id}
                                          type="button"
                                          className={`cc-split-chip${split.reimbursed ? ' is-reimbursed' : ''}`}
                                          aria-pressed={split.reimbursed}
                                          disabled={busyKey !== null}
                                          title={
                                            split.reimbursed
                                              ? 'Marked reimbursed. Click to mark pending.'
                                              : 'Click to mark reimbursed.'
                                          }
                                          onClick={() =>
                                            void handleToggleSplit(
                                              bill,
                                              split.id,
                                              split.reimbursed,
                                            )
                                          }
                                        >
                                          <span>{split.member_label}</span>
                                          <span className="fig">
                                            {formatInrSummary(split.amount_paise)}
                                          </span>
                                          {split.reimbursed && (
                                            <IconCheck size={12} />
                                          )}
                                        </button>
                                      ))}
                                    </div>
                                  ) : (
                                    <span className="muted">-</span>
                                  )}
                                </td>
                                <td className="num fig">
                                  {bill ? formatInr(bill.own_pocket_paise) : <span className="muted">-</span>}
                                </td>
                                <td>
                                  {bill ? (
                                    <>
                                      <span
                                        className={billStatusPillClass(
                                          bill.status,
                                          Boolean(badge?.overdue),
                                        )}
                                      >
                                        {badge?.overdue && bill.status !== 'paid'
                                          ? 'Overdue'
                                          : billStatusLabel(bill.status)}
                                      </span>
                                      {bill.paid_via_app && (
                                        <div className="cell-sub muted">
                                          via {bill.paid_via_app}
                                        </div>
                                      )}
                                    </>
                                  ) : (
                                    <span className="status-pill status-muted">No bill</span>
                                  )}
                                </td>
                                <td className="cell-actions">
                                  <div className="row-actions-inline">
                                    {canMarkPaid && bill ? (
                                      <button
                                        type="button"
                                        className="btn-outline btn-sm"
                                        onClick={() => {
                                          clearFeedback();
                                          setPayTarget({ card, bill });
                                        }}
                                      >
                                        Mark paid
                                      </button>
                                    ) : !bill ? (
                                      <button
                                        type="button"
                                        className="btn-outline btn-sm"
                                        onClick={() => {
                                          clearFeedback();
                                          setBillEditorTarget({ card, bill: null });
                                        }}
                                      >
                                        Enter bill
                                      </button>
                                    ) : null}
                                    <ActionMenu
                                      label={`Actions for ${card.name}`}
                                      actions={billRowActions(card, bill)}
                                    />
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <ul className="mobile-card-list mobile-only">
                    {sortedBillRows.map(({ card, bill, carryOver }) => {
                      const badge = bill ? dueBadge(bill) : null;
                      const unpaid = bill ? billUnpaidPaise(bill) : 0;
                      const canMarkPaid = Boolean(bill && unpaid > 0);
                      const defaultDates = defaultBillDates(card, billingMonth);
                      return (
                        <li key={`${card.id}-${bill?.id ?? 'none'}`} className="mobile-card">
                          <div className="mobile-card-row">
                            <div className="mobile-card-main">
                              <div className="mobile-card-title cc-mobile-title-row">
                                <CardNameControl card={card} onOpen={openCardStats} />
                                {resolvedDefaultCardId === card.id && (
                                  <span className="status-pill status-active cc-default-badge">
                                    Default
                                  </span>
                                )}
                              </div>
                              <div className="mobile-card-meta">
                                {card.issuer ? `${card.issuer} · ` : ''}
                                {carryOver && bill
                                  ? `Carried over from ${formatMonthShort(bill.billing_month)} · `
                                  : ''}
                                <span className={badge?.urgent ? 'cc-due-urgent' : undefined}>
                                  Due {formatShortDate(bill?.due_date ?? defaultDates.dueDate)}
                                  {badge ? ` · ${badge.text}` : ''}
                                </span>
                              </div>
                            </div>
                            <div className="mobile-card-side">
                              <div className="mobile-card-value fig">
                                {bill ? formatInr(bill.statement_amount_paise) : '-'}
                              </div>
                              {bill && (
                                <div className="mobile-card-change fig muted">
                                  Own {formatInrSummary(bill.own_pocket_paise)}
                                </div>
                              )}
                            </div>
                          </div>

                          {bill && bill.splits.length > 0 && (
                            <div className="cc-mobile-splits">
                              {bill.splits.map((split) => (
                                <button
                                  key={split.id}
                                  type="button"
                                  className={`cc-split-chip${split.reimbursed ? ' is-reimbursed' : ''}`}
                                  aria-pressed={split.reimbursed}
                                  disabled={busyKey !== null}
                                  onClick={() =>
                                    void handleToggleSplit(bill, split.id, split.reimbursed)
                                  }
                                >
                                  <span>{split.member_label}</span>
                                  <span className="fig">
                                    {formatInrSummary(split.amount_paise)}
                                  </span>
                                  {split.reimbursed && <IconCheck size={12} />}
                                </button>
                              ))}
                            </div>
                          )}

                          <div className="mobile-card-foot">
                            <div className="cc-mobile-status">
                              {bill ? (
                                <span
                                  className={billStatusPillClass(
                                    bill.status,
                                    Boolean(badge?.overdue),
                                  )}
                                >
                                  {badge?.overdue && bill.status !== 'paid'
                                    ? 'Overdue'
                                    : billStatusLabel(bill.status)}
                                </span>
                              ) : (
                                <span className="status-pill status-muted">No bill</span>
                              )}
                              {bill?.paid_via_app && (
                                <span className="muted small">{bill.paid_via_app}</span>
                              )}
                            </div>
                            <div className="mobile-card-actions">
                              {canMarkPaid && bill ? (
                                <button
                                  type="button"
                                  className="btn-outline btn-sm"
                                  onClick={() => {
                                    clearFeedback();
                                    setPayTarget({ card, bill });
                                  }}
                                >
                                  Mark paid
                                </button>
                              ) : !bill ? (
                                <button
                                  type="button"
                                  className="btn-outline btn-sm"
                                  onClick={() => {
                                    clearFeedback();
                                    setBillEditorTarget({ card, bill: null });
                                  }}
                                >
                                  Enter bill
                                </button>
                              ) : null}
                              <ActionMenu
                                label={`Actions for ${card.name}`}
                                actions={billRowActions(card, bill)}
                              />
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </>
          )}

          {tab === 'cards' && (
            <>
              {activeCards.length === 0 ? (
                <section className="card empty-card">
                  <EmptyState
                    title="No active credit cards"
                    action={{
                      label: 'Add card',
                      onClick: () => {
                        clearFeedback();
                        setShowAddCard(true);
                      },
                    }}
                  >
                    Add a card to keep track of credit limits, billing dates and annual fees.
                  </EmptyState>
                </section>
              ) : (
                <>
                  <div className="cc-cards-toolbar">
                    <div className="cc-cards-toolbar-controls">
                      <label className="cc-sort-field" htmlFor="cc-card-sort">
                        <span>Sort</span>
                        <div className="cc-sort-control">
                          <select
                            id="cc-card-sort"
                            className="input"
                            value={cardSortOptionValue(cardSort)}
                            onChange={(event) =>
                              setCardSort(cardSortFromOption(event.target.value))
                            }
                          >
                            {CARD_SORT_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="btn-outline btn-sm loans-sort-dir-btn cc-sort-dir-btn"
                            disabled={!cardSort}
                            aria-label={
                              cardSort
                                ? `Sort direction: ${cardSort.direction === 'asc' ? 'ascending' : 'descending'}. Toggle direction.`
                                : 'Sort direction: default order. Choose a sort field to toggle direction.'
                            }
                            onClick={() => {
                              if (!cardSort) return;
                              setCardSort({
                                ...cardSort,
                                direction: cardSort.direction === 'asc' ? 'desc' : 'asc',
                              });
                            }}
                          >
                            <span aria-hidden="true">
                              {cardSort?.direction === 'desc' ? '▼' : '▲'}
                            </span>
                          </button>
                        </div>
                      </label>
                      {cardSort && (
                        <button
                          type="button"
                          className="btn-quiet btn-sm cc-clear-sort"
                          onClick={() => setCardSort(null)}
                        >
                          Clear sort
                        </button>
                      )}
                      <div className="cc-default-card-bar">
                        <label
                          className="cc-sort-field"
                          htmlFor="cc-default-card"
                          title="Pre-selected in Expenses when payment method is Credit card"
                        >
                          <span>Default card</span>
                          <select
                            id="cc-default-card"
                            className="input"
                            value={resolvedDefaultCardId ?? ''}
                            onChange={(event) => handleDefaultCardChange(event.target.value)}
                          >
                            <option value="">None</option>
                            {activeCards.map((card) => (
                              <option key={card.id} value={card.id}>
                                {cardDisplayName(card)}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    </div>
                    <div className="cc-cards-toolbar-actions">
                      {cardsWithPassword.length > 0 && (
                        <button
                          type="button"
                          className="btn-outline btn-sm cc-global-pw-toggle"
                          aria-pressed={showAllPasswords}
                          disabled={revealingAllPasswords}
                          onClick={() => void handleToggleAllPasswords()}
                        >
                          {showAllPasswords ? (
                            <IconEyeOff size={15} />
                          ) : (
                            <IconEye size={15} />
                          )}{' '}
                          {revealingAllPasswords
                            ? 'Loading passwords…'
                            : showAllPasswords
                              ? 'Hide passwords'
                              : 'Show passwords'}
                        </button>
                      )}
                      <div className="cc-columns-control desktop-only" ref={columnsMenuRef}>
                        <button
                          ref={columnsButtonRef}
                          type="button"
                          className={`btn-quiet btn-sm cc-columns-btn${columnsMenuOpen ? ' is-open' : ''}`}
                          aria-label={`Columns (${visibleColumnCount}/${CARD_OPTIONAL_COLUMNS.length})`}
                          aria-expanded={columnsMenuOpen}
                          aria-controls={columnsPanelId}
                          onClick={() => setColumnsMenuOpen((open) => !open)}
                        >
                          <IconColumns size={15} /> Columns ({visibleColumnCount}/
                          {CARD_OPTIONAL_COLUMNS.length})
                        </button>
                        {columnsMenuOpen && (
                          <div
                            id={columnsPanelId}
                            className="cc-columns-popover"
                            role="group"
                            aria-label="Toggle table columns"
                          >
                            <div className="cc-columns-popover-head">
                              <span>Visible columns</span>
                              {hasAnyHiddenColumn && (
                                <button
                                  type="button"
                                  className="lnk-btn small"
                                  onClick={resetCardColumns}
                                >
                                  Show all
                                </button>
                              )}
                            </div>
                            <div className="cc-columns-list">
                              {CARD_OPTIONAL_COLUMNS.map((column) => (
                                <label key={column.key} className="cc-columns-option">
                                  <input
                                    type="checkbox"
                                    checked={visibleColumns[column.key]}
                                    onChange={() => toggleCardColumn(column.key)}
                                  />
                                  <span>{column.label}</span>
                                </label>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                  <div className="card desktop-only">
                    <div className="table-scroll in-card" tabIndex={0} role="region" aria-label="All active credit cards">
                      <table className="data-table cc-cards-table">
                        <thead>
                          <tr>
                            <SortableHeader
                              label="Card"
                              column="card"
                              sort={cardSort}
                              onSort={handleCardSort}
                            />
                            {visibleColumns.limit && (
                              <SortableHeader
                                label="Limit"
                                column="limit"
                                align="num"
                                sort={cardSort}
                                onSort={handleCardSort}
                              />
                            )}
                            {visibleColumns.billingDays && (
                              <SortableHeader
                                label="Stmt / Due day"
                                column="billingDays"
                                align="num"
                                sort={cardSort}
                                onSort={handleCardSort}
                              />
                            )}
                            {visibleColumns.annualFee && (
                              <SortableHeader
                                label="Annual fee"
                                column="annualFee"
                                align="num"
                                sort={cardSort}
                                onSort={handleCardSort}
                              />
                            )}
                            {visibleColumns.pdfPassword && (
                              <th className={tableColumnClass('text')}>PDF password</th>
                            )}
                            <th className={tableColumnClass('actions')}>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {sortedActiveCards.map((card) => {
                            const isRevealed = card.id in revealedPasswords;
                            const revealedValue = isRevealed ? revealedPasswords[card.id] : null;
                            const cardSub = [card.issuer, card.owner]
                              .filter(Boolean)
                              .join(' · ');
                            return (
                              <tr key={card.id}>
                                <td>
                                  <div className="cell-title cc-card-title-line">
                                    <CardNameControl card={card} onOpen={openCardStats} />
                                    {resolvedDefaultCardId === card.id && (
                                      <span className="status-pill status-active cc-default-badge">
                                        Default
                                      </span>
                                    )}
                                  </div>
                                  {cardSub && (
                                    <div className="cell-sub muted">{cardSub}</div>
                                  )}
                                </td>
                                {visibleColumns.limit && (
                                  <td className="num fig">
                                    {card.credit_limit_paise ? (
                                      formatInrSummary(card.credit_limit_paise)
                                    ) : (
                                      <span className="muted">-</span>
                                    )}
                                  </td>
                                )}
                                {visibleColumns.billingDays && (
                                  <td className="num fig">
                                    {card.statement_day
                                      ? `${card.statement_day} / ${card.due_day}`
                                      : String(card.due_day)}
                                  </td>
                                )}
                                {visibleColumns.annualFee && (
                                  <td className="num fig">
                                    <div>
                                      {card.annual_fee_paise > 0
                                        ? formatInrSummary(card.annual_fee_paise)
                                        : 'Free'}
                                    </div>
                                    {card.fee_renewal_month && (
                                      <div className="cell-sub muted">
                                        Renews {renewalMonthLabel(card.fee_renewal_month)}
                                      </div>
                                    )}
                                  </td>
                                )}
                                {visibleColumns.pdfPassword && (
                                  <td>
                                    {card.has_statement_password ? (
                                      <div className="cc-password-cell">
                                        {isRevealed ? (
                                          <>
                                            <code className="cc-password-value">
                                              {revealedValue ?? '-'}
                                            </code>
                                            <button
                                              type="button"
                                              className="lnk-btn small"
                                              aria-label={`Hide PDF password for ${card.name}`}
                                              onClick={() => hideSinglePassword(card.id)}
                                            >
                                              Hide
                                            </button>
                                          </>
                                        ) : (
                                          <button
                                            type="button"
                                            className="lnk-btn small"
                                            aria-label={`Reveal PDF password for ${card.name}`}
                                            disabled={revealingCardId !== null || revealingAllPasswords}
                                            onClick={() => void handleRevealPassword(card)}
                                          >
                                            {revealingCardId === card.id || revealingAllPasswords
                                              ? 'Loading…'
                                              : 'Reveal'}
                                          </button>
                                        )}
                                      </div>
                                    ) : (
                                      <span className="muted">-</span>
                                    )}
                                  </td>
                                )}
                                <td className="cell-actions">
                                  <div className="row-actions-inline">
                                    <CardEditButton card={card} onEdit={openCardEditor} />
                                    <ActionMenu
                                      label={`Actions for ${card.name}`}
                                      actions={cardRowActions(card)}
                                    />
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <ul className="mobile-card-list mobile-only">
                    {sortedActiveCards.map((card) => {
                      const isRevealed = card.id in revealedPasswords;
                      const revealedValue = isRevealed ? revealedPasswords[card.id] : null;
                      return (
                        <li key={card.id} className="mobile-card">
                          <div className="mobile-card-row">
                            <div className="mobile-card-main">
                              <div className="mobile-card-title cc-mobile-title-row">
                                <CardNameControl card={card} onOpen={openCardStats} />
                                {resolvedDefaultCardId === card.id && (
                                  <span className="status-pill status-active cc-default-badge">
                                    Default
                                  </span>
                                )}
                              </div>
                              <div className="mobile-card-meta">
                                {[
                                  card.issuer,
                                  card.owner,
                                  `Due day ${card.due_day}`,
                                  card.fee_renewal_month
                                    ? `Renewal ${renewalMonthLabel(card.fee_renewal_month)}`
                                    : null,
                                ]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </div>
                            </div>
                            <div className="mobile-card-side">
                              <div className="mobile-card-value fig">
                                {card.credit_limit_paise
                                  ? formatInrSummary(card.credit_limit_paise)
                                  : '-'}
                              </div>
                              <div className="mobile-card-change muted">
                                {card.annual_fee_paise > 0
                                  ? `${formatInrSummary(card.annual_fee_paise)}/yr`
                                  : 'No annual fee'}
                              </div>
                            </div>
                          </div>
                          {card.has_statement_password && isRevealed && (
                            <div className="cc-mobile-password-row">
                              <span className="muted small">PDF password:</span>
                              <code className="cc-password-value">
                                {revealedValue ?? '-'}
                              </code>
                              <button
                                type="button"
                                className="lnk-btn small"
                                aria-label={`Hide PDF password for ${card.name}`}
                                onClick={() => hideSinglePassword(card.id)}
                              >
                                Hide
                              </button>
                            </div>
                          )}
                          <div className="mobile-card-foot">
                            <div className="cc-mobile-status">
                              {card.has_statement_password && !isRevealed && (
                                <span className="muted small">PDF password saved</span>
                              )}
                            </div>
                            <div className="mobile-card-actions">
                              <CardEditButton card={card} onEdit={openCardEditor} />
                              <ActionMenu
                                label={`Actions for ${card.name}`}
                                actions={cardRowActions(card)}
                              />
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </>
          )}

          {tab === 'waivers' && (
            <>
              {waiverCards.length === 0 ? (
                <section className="card empty-card">
                  <EmptyState title="No annual fee cards">
                    Cards with an annual fee or fee-waiver spend threshold appear here with
                    year-to-date progress.
                  </EmptyState>
                </section>
              ) : (
                <>
                  <div className="card desktop-only">
                    <div className="table-scroll in-card" tabIndex={0} role="region" aria-label="Annual fee waiver progress">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th className={tableColumnClass('text')}>Card</th>
                            <th className={tableColumnClass('num')}>Annual fee</th>
                            <th className={tableColumnClass('text')}>Renewal</th>
                            <th className={tableColumnClass('num')}>Spend ({selectedYear})</th>
                            <th className={tableColumnClass('num')}>Waiver target</th>
                            <th className={tableColumnClass('text')}>Progress</th>
                            <th className={tableColumnClass('actions')}>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {waiverCards.map((card) => {
                            const spent = ytdSpendByCard.get(card.id) ?? 0;
                            const target = card.fee_waiver_spend_paise ?? 0;
                            const pct = target > 0 ? Math.min(100, (spent / target) * 100) : null;
                            const waived = target > 0 && spent >= target;
                            return (
                              <tr key={card.id}>
                                <td>
                                  <div className="cell-title">
                                    <CardNameControl card={card} onOpen={openCardStats} />
                                  </div>
                                  {card.issuer && (
                                    <div className="cell-sub muted">{card.issuer}</div>
                                  )}
                                </td>
                                <td className="num fig">
                                  {formatInrSummary(card.annual_fee_paise)}
                                </td>
                                <td>{renewalMonthLabel(card.fee_renewal_month)}</td>
                                <td className="num fig">{formatInrSummary(spent)}</td>
                                <td className="num fig">
                                  {target > 0 ? formatInrSummary(target) : <span className="muted">-</span>}
                                </td>
                                <td>
                                  {pct !== null ? (
                                    <div className="loan-progress">
                                      <Meter
                                        value={pct}
                                        label={`${pct.toFixed(0)}% of waiver target`}
                                      />
                                      <span className="loan-progress-pct fig">
                                        {waived ? 'Waived' : `${pct.toFixed(0)}%`}
                                      </span>
                                    </div>
                                  ) : (
                                    <span className="muted">No target set</span>
                                  )}
                                </td>
                                <td className="cell-actions">
                                  <button
                                    type="button"
                                    className="btn-outline btn-sm"
                                    aria-label={`Edit fee waiver for ${card.name}`}
                                    onClick={() => openCardEditor(card, { fromWaivers: true })}
                                  >
                                    <IconEdit size={15} /> Edit
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <ul className="mobile-card-list mobile-only">
                    {waiverCards.map((card) => {
                      const spent = ytdSpendByCard.get(card.id) ?? 0;
                      const target = card.fee_waiver_spend_paise ?? 0;
                      const pct = target > 0 ? Math.min(100, (spent / target) * 100) : null;
                      const waived = target > 0 && spent >= target;
                      return (
                        <li key={card.id} className="mobile-card">
                          <div className="mobile-card-row">
                            <div className="mobile-card-main">
                              <div className="mobile-card-title cc-mobile-title-row">
                                <CardNameControl card={card} onOpen={openCardStats} />
                                {resolvedDefaultCardId === card.id && (
                                  <span className="status-pill status-active cc-default-badge">
                                    Default
                                  </span>
                                )}
                              </div>
                              <div className="mobile-card-meta">
                                Fee {formatInrSummary(card.annual_fee_paise)}
                                {card.fee_renewal_month
                                  ? ` · Renewal ${renewalMonthLabel(card.fee_renewal_month)}`
                                  : ''}
                              </div>
                            </div>
                            <div className="mobile-card-side">
                              <div className="mobile-card-value fig">
                                {formatInrSummary(spent)}
                              </div>
                              <div className="mobile-card-change muted fig">
                                {target > 0
                                  ? `of ${formatInrSummary(target)}`
                                  : 'No target'}
                              </div>
                            </div>
                          </div>
                          {pct !== null && (
                            <div className="loan-mobile-progress">
                              <div className="loan-progress">
                                <Meter
                                  value={pct}
                                  label={`${pct.toFixed(0)}% of waiver target`}
                                />
                                <span className="loan-progress-pct fig">
                                  {waived ? 'Waived' : `${pct.toFixed(0)}%`}
                                </span>
                              </div>
                            </div>
                          )}
                          <div className="mobile-card-actions cc-waiver-actions">
                            <button
                              type="button"
                              className="btn-outline btn-sm"
                              aria-label={`Edit fee waiver for ${card.name}`}
                              onClick={() => openCardEditor(card, { fromWaivers: true })}
                            >
                              <IconEdit size={15} /> Edit fee waiver
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </>
          )}

          {tab === 'closed' && (
            <>
              {closedCards.length === 0 ? (
                <section className="card empty-card">
                  <EmptyState title="No closed cards">
                    Cards you close move here so historical bills stay preserved.
                  </EmptyState>
                </section>
              ) : (
                <>
                  <div className="card desktop-only">
                    <div className="table-scroll in-card" tabIndex={0} role="region" aria-label="Closed credit cards">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th className={tableColumnClass('text')}>Card</th>
                            <th className={tableColumnClass('num')}>Limit</th>
                            <th className={tableColumnClass('text')}>Status</th>
                            <th className={tableColumnClass('actions')}>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {closedCards.map((card) => {
                            const cardSub = [card.issuer, card.owner]
                              .filter(Boolean)
                              .join(' · ');
                            return (
                              <tr key={card.id}>
                                <td>
                                  <div className="cell-title">
                                    <CardNameControl card={card} onOpen={openCardStats} />
                                  </div>
                                  {cardSub && (
                                    <div className="cell-sub muted">{cardSub}</div>
                                  )}
                                </td>
                                <td className="num fig">
                                  {card.credit_limit_paise ? (
                                    formatInrSummary(card.credit_limit_paise)
                                  ) : (
                                    <span className="muted">-</span>
                                  )}
                                </td>
                                <td>
                                  <span className="status-pill status-muted">
                                    {cardStatusDisplayLabel(card)}
                                  </span>
                                </td>
                                <td className="cell-actions">
                                  <div className="row-actions-inline">
                                    <CardEditButton card={card} onEdit={openCardEditor} />
                                    <ActionMenu
                                      label={`Actions for ${card.name}`}
                                      actions={cardRowActions(card)}
                                    />
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <ul className="mobile-card-list mobile-only">
                    {closedCards.map((card) => (
                      <li key={card.id} className="mobile-card">
                        <div className="mobile-card-row">
                          <div className="mobile-card-main">
                            <div className="mobile-card-title cc-mobile-title-row">
                              <CardNameControl card={card} onOpen={openCardStats} />
                            </div>
                            <div className="mobile-card-meta">
                              {[
                                card.issuer ?? 'Closed card',
                                card.owner,
                                cardStatusDisplayLabel(card),
                              ]
                                .filter(Boolean)
                                .join(' · ')}
                            </div>
                          </div>
                          <div className="mobile-card-side">
                            <span className="status-pill status-muted">Closed</span>
                          </div>
                        </div>
                        <div className="mobile-card-foot">
                          <span className="muted small">
                            {card.credit_limit_paise
                              ? `Limit ${formatInrSummary(card.credit_limit_paise)}`
                              : 'No limit recorded'}
                          </span>
                          <div className="mobile-card-actions">
                            <CardEditButton card={card} onEdit={openCardEditor} />
                            <ActionMenu
                              label={`Actions for ${card.name}`}
                              actions={cardRowActions(card)}
                            />
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </>
      )}

      {showAddCard && (
        <CreditCardFormSheet
          owners={owners}
          defaultOwner={defaultCardOwner(owners, user?.name, defaultOwnerName)}
          returnFocusRef={addButtonRef}
          onClose={() => setShowAddCard(false)}
          onSaved={(saved) => {
            setShowAddCard(false);
            setNotice(`${saved.name} added.`);
            reloadCards();
          }}
        />
      )}

      {editingCard && (
        <CreditCardFormSheet
          card={editingCard}
          owners={owners}
          returnFocusRef={addButtonRef}
          onClose={() => {
            const fromStats = editCardFromStatsRef.current;
            editCardFromWaiverRef.current = false;
            editCardFromStatsRef.current = false;
            if (fromStats) {
              pendingCardEditFocusRef.current = {
                cardId: editingCard.id,
                origin: 'stats',
                waitForReload: false,
                baselineCards: null,
              };
            }
            setEditingCard(null);
          }}
          onSaved={(saved) => {
            const fromWaivers = editCardFromWaiverRef.current;
            const fromStats = editCardFromStatsRef.current;
            editCardFromWaiverRef.current = false;
            editCardFromStatsRef.current = false;
            setEditingCard(null);
            setNotice(`${saved.name} updated.`);
            const removedFromWaivers =
              fromWaivers &&
              tab === 'waivers' &&
              (saved.status !== 'active' || !cardHasFeeWaiver(saved));
            const origin: 'card' | 'waiver' | 'stats' = fromStats
              ? 'stats'
              : removedFromWaivers
                ? 'waiver'
                : 'card';
            if (!fromWaivers || removedFromWaivers) {
              pendingCardEditFocusRef.current = {
                cardId: saved.id,
                origin,
                waitForReload: true,
                baselineCards: cards,
              };
            }
            reloadAll();
          }}
        />
      )}

      {billEditorTarget && (
        <BillFormSheet
          card={billEditorTarget.card}
          bill={billEditorTarget.bill}
          billingMonth={billEditorTarget.bill?.billing_month ?? billingMonth}
          owners={owners}
          bankAssets={bankAssets}
          paidViaOptions={paidViaOptions}
          returnFocusRef={addButtonRef}
          onClose={() => setBillEditorTarget(null)}
          onSaved={(saved) => {
            setBillEditorTarget(null);
            setNotice(
              `Bill saved for ${billEditorTarget.card.name} (${formatMonth(saved.billing_month)}).`,
            );
            reloadBills();
          }}
        />
      )}

      {payTarget && (
        <MarkPaidSheet
          card={payTarget.card}
          bill={payTarget.bill}
          bankAssets={bankAssets}
          paidViaOptions={paidViaOptions}
          returnFocusRef={addButtonRef}
          onClose={() => setPayTarget(null)}
          onSaved={(saved) => {
            setPayTarget(null);
            setNotice(
              saved.status === 'paid'
                ? `${payTarget.card.name} (${formatMonth(saved.billing_month)}) marked paid.`
                : `Partial payment recorded for ${payTarget.card.name} (${formatMonth(saved.billing_month)}).`,
            );
            reloadBills();
          }}
        />
      )}

      {statsCard && (
        <CardStatsSheet
          card={statsCard}
          bills={allBills ?? []}
          billingMonth={billingMonth}
          onClose={() => setStatsCardId(null)}
          onSelectMonth={(month) => {
            pendingStatsFocusRef.current = { cardId: statsCard.id, month };
            setBillingMonth(month);
            setStatsCardId(null);
          }}
          onEnterBill={(card) => {
            setStatsCardId(null);
            clearFeedback();
            setBillEditorTarget({ card, bill: null });
          }}
          onEdit={openCardEditorFromStats}
        />
      )}
    </div>
  );
}

type CardStatsTab = 'history' | 'details';

const CARD_STATS_TABS: readonly { value: CardStatsTab; label: string }[] = [
  { value: 'history', label: 'Spending history' },
  { value: 'details', label: 'Card details' },
];

function renewalDetailLabel(month: number | null, referenceMonth: string): string {
  if (!month || month < 1 || month > 12) return '-';
  const year = Number(referenceMonth.slice(0, 4));
  const currentMonth = Number(referenceMonth.slice(5, 7));
  if (!year || !currentMonth) return MONTH_NAMES[month - 1];
  const targetYear = month < currentMonth ? year + 1 : year;
  return `${MONTH_NAMES[month - 1]} ${targetYear}`;
}

function CardStatsSheet({
  card,
  bills,
  billingMonth,
  onClose,
  onSelectMonth,
  onEnterBill,
  onEdit,
}: {
  card: CreditCard;
  bills: CreditCardBill[];
  billingMonth: string;
  onClose: () => void;
  onSelectMonth: (month: string) => void;
  onEnterBill: (card: CreditCard) => void;
  onEdit: (card: CreditCard) => void;
}) {
  const [activeTab, setActiveTab] = useState<CardStatsTab>('history');
  const baseId = useId();
  const bodyRef = useRef<HTMLDivElement>(null);
  const tabRefs = useRef<Record<CardStatsTab, HTMLButtonElement | null>>({
    history: null,
    details: null,
  });

  const historyBills = useMemo(() => cardHistoryBills(card, bills), [card, bills]);
  const stats = useMemo(
    () => cardSpendingStats(card.id, historyBills, billingMonth),
    [card.id, historyBills, billingMonth],
  );
  const selectedYear = billingMonth.slice(0, 4);
  const showYtd = stats.billCount > 0 && stats.ytdStatementPaise !== stats.totalStatementPaise;
  const isClosed = card.status === 'closed';
  const statusLabel = cardStatusDisplayLabel(card);

  useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [activeTab]);

  function handleTabKeyDown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    let nextIndex = index;
    if (event.key === 'ArrowRight') {
      nextIndex = (index + 1) % CARD_STATS_TABS.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + CARD_STATS_TABS.length) % CARD_STATS_TABS.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = CARD_STATS_TABS.length - 1;
    } else {
      return;
    }
    event.preventDefault();
    const next = CARD_STATS_TABS[nextIndex];
    setActiveTab(next.value);
    tabRefs.current[next.value]?.focus();
  }

  function renderStatusPill(bill: CreditCardBill) {
    const badge = dueBadge(bill);
    const overdue = Boolean(badge?.overdue) && bill.status !== 'paid';
    return (
      <span className={billStatusPillClass(bill.status, Boolean(badge?.overdue))}>
        {overdue ? 'Overdue' : billStatusLabel(bill.status)}
      </span>
    );
  }

  function renderPaidInfo(bill: CreditCardBill) {
    if (bill.status === 'partial') {
      return <div className="cell-sub muted">Paid {formatInr(bill.paid_amount_paise)}</div>;
    }
    if (bill.status === 'paid') {
      return (
        <div className="cell-sub muted">
          {bill.paid_on ? `Paid ${formatShortDate(bill.paid_on)}` : 'Paid in full'}
        </div>
      );
    }
    return null;
  }

  const tabs = (
    <div className="stats-tabs" role="tablist" aria-label="Card stats sections">
      {CARD_STATS_TABS.map((item, index) => {
        const selected = activeTab === item.value;
        return (
          <button
            key={item.value}
            ref={(element) => {
              tabRefs.current[item.value] = element;
            }}
            type="button"
            id={`${baseId}-tab-${item.value}`}
            role="tab"
            className={`stats-tab${selected ? ' current' : ''}`}
            aria-selected={selected}
            aria-controls={`${baseId}-panel-${item.value}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => setActiveTab(item.value)}
            onKeyDown={(event) => handleTabKeyDown(event, index)}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );

  const headerSubtitle = (
    <>
      <span className={`status-pill ${isClosed ? 'status-muted' : 'status-active'}`}>
        {statusLabel}
      </span>
      <span>Owner: {card.owner ?? 'Unassigned'}</span>
      {card.issuer && <span>{card.issuer}</span>}
    </>
  );

  return (
    <Sheet
      open
      title={cardAccessibleName(card)}
      eyebrow="Card stats"
      variant="stats"
      onClose={onClose}
      subtitle={headerSubtitle}
      tabs={tabs}
      bodyRef={bodyRef}
      headerActions={
        <button
          type="button"
          className="btn-outline btn-sm cc-stats-edit-btn"
          aria-label={`Edit card ${cardAccessibleName(card)}`}
          title={`Edit card ${cardAccessibleName(card)}`}
          onClick={() => onEdit(card)}
        >
          <IconEdit size={15} /> Edit card
        </button>
      }
    >
      <div
        id={`${baseId}-panel-history`}
        role="tabpanel"
        aria-labelledby={`${baseId}-tab-history`}
        tabIndex={0}
        hidden={activeTab !== 'history'}
        className="cc-stats-panel"
      >
        {stats.billCount === 0 ? (
          <div className="cc-stats-empty">
            <EmptyState
              title={isClosed ? 'No bills recorded' : 'No bills recorded yet'}
              action={
                isClosed
                  ? undefined
                  : { label: 'Enter bill', onClick: () => onEnterBill(card) }
              }
            >
              {isClosed
                ? 'No bills were recorded for this card.'
                : 'Enter a monthly statement to start tracking spending for this card.'}
            </EmptyState>
          </div>
        ) : (
          <>
            <section className="cc-stats-total" aria-label="Total billed">
              <span className="cc-stats-total-label">Total billed</span>
              <strong className="cc-stats-total-value fig">
                {formatInr(stats.totalStatementPaise)}
              </strong>
              <p className="cc-stats-hint">
                Sum of monthly statement amounts across {stats.billCount}{' '}
                {stats.billCount === 1 ? 'bill' : 'bills'}; excludes bill payments and
                logged expenses.
              </p>
            </section>

            <section className="cc-stats-section" aria-label="Spending summary">
              <h3 className="cc-stats-heading">Summary</h3>
              <div className="cc-stats-grid">
                {showYtd && (
                  <div className="cc-stats-item">
                    <span className="cc-stats-label">YTD {selectedYear}</span>
                    <strong className="cc-stats-value fig">
                      {formatInr(stats.ytdStatementPaise)}
                    </strong>
                    <span className="cc-stats-hint">
                      Bills through {formatMonthShort(billingMonth)}
                    </span>
                  </div>
                )}
                <div className="cc-stats-item">
                  <span className="cc-stats-label">Average statement</span>
                  <strong className="cc-stats-value fig">
                    {stats.averageStatementPaise !== null
                      ? formatInr(stats.averageStatementPaise)
                      : '-'}
                  </strong>
                  <span className="cc-stats-hint">
                    Across {stats.billCount} {stats.billCount === 1 ? 'bill' : 'bills'}
                  </span>
                </div>
                <div className="cc-stats-item">
                  <span className="cc-stats-label">Paid</span>
                  <strong className="cc-stats-value fig">
                    {formatInr(stats.paidAmountPaise)}
                  </strong>
                  <span className="cc-stats-hint">
                    {stats.paidBillCount} {stats.paidBillCount === 1 ? 'bill' : 'bills'} paid
                  </span>
                </div>
                <div className="cc-stats-item">
                  <span className="cc-stats-label">Outstanding</span>
                  <strong className="cc-stats-value fig">
                    {formatInr(stats.outstandingPaise)}
                  </strong>
                  <span className="cc-stats-hint">
                    {stats.unpaidBillCount}{' '}
                    {stats.unpaidBillCount === 1 ? 'bill' : 'bills'} unpaid or partial
                  </span>
                </div>
                <div className="cc-stats-item">
                  <span className="cc-stats-label">Splits</span>
                  <strong className="cc-stats-value fig">
                    {formatInr(stats.splitsTotalPaise)}
                  </strong>
                  <span className="cc-stats-hint">Reimbursable shares</span>
                </div>
                <div className="cc-stats-item">
                  <span className="cc-stats-label">Own pocket</span>
                  <strong className="cc-stats-value fig">
                    {formatInr(stats.ownPocketTotalPaise)}
                  </strong>
                  <span className="cc-stats-hint">After splits</span>
                </div>
              </div>
            </section>

            <section
              className="cc-stats-section"
              aria-labelledby={`${baseId}-monthly-heading`}
            >
              <h3 id={`${baseId}-monthly-heading`} className="cc-stats-heading">
                Monthly bills
              </h3>
              <p className="cc-history-note">
                Newest first. Choose a month to view its bills on the Credit cards page.
              </p>

              <table className="data-table cc-history-table desktop-only">
                <caption className="sr-only">
                  Monthly statement history for {cardAccessibleName(card)}
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className={tableColumnClass('text')}>
                      Month
                    </th>
                    <th scope="col" className={tableColumnClass('num')}>
                      Statement
                    </th>
                    <th scope="col" className={tableColumnClass('text')}>
                      Status
                    </th>
                    <th scope="col" className={tableColumnClass('num')}>
                      Own pocket
                    </th>
                    <th scope="col" className={tableColumnClass('actions')}>
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {historyBills.map((bill) => (
                    <tr key={bill.id}>
                      <th scope="row" className="cc-history-month">
                        {formatMonthShort(bill.billing_month)}
                      </th>
                      <td className="num fig">
                        {formatInr(bill.statement_amount_paise)}
                      </td>
                      <td>
                        {renderStatusPill(bill)}
                        {renderPaidInfo(bill)}
                      </td>
                      <td className="num fig">{formatInr(bill.own_pocket_paise)}</td>
                      <td className="cell-actions">
                        <button
                          type="button"
                          className="btn-outline btn-sm"
                          aria-label={`View ${formatMonth(bill.billing_month)} bill`}
                          onClick={() => onSelectMonth(bill.billing_month)}
                        >
                          View month
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <ul className="cc-history-list">
                {historyBills.map((bill) => (
                  <li key={bill.id}>
                    <button
                      type="button"
                      className="cc-history-row"
                      aria-label={`View ${formatMonth(bill.billing_month)} bill, statement ${formatInr(bill.statement_amount_paise)}, ${billStatusLabel(bill.status)}`}
                      onClick={() => onSelectMonth(bill.billing_month)}
                    >
                      <span className="cc-history-row-main">
                        <strong>{formatMonthShort(bill.billing_month)}</strong>
                        <strong className="fig">
                          {formatInr(bill.statement_amount_paise)}
                        </strong>
                      </span>
                      <span className="cc-history-row-meta">
                        {renderStatusPill(bill)}
                        <span className="muted fig">
                          Own {formatInrSummary(bill.own_pocket_paise)}
                        </span>
                        <span className="cc-history-view">View month</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>

              {isClosed && (
                <p className="cc-history-closed-note">
                  History ends at {statusLabel}.
                </p>
              )}
            </section>
          </>
        )}
      </div>

      <div
        id={`${baseId}-panel-details`}
        role="tabpanel"
        aria-labelledby={`${baseId}-tab-details`}
        tabIndex={0}
        hidden={activeTab !== 'details'}
        className="cc-stats-panel"
      >
        <section className="cc-stats-section" aria-label="Card details">
          <h3 className="cc-stats-heading">Card details</h3>
          <dl className="cc-details-grid">
            <div className="cc-detail-item">
              <dt>Issuer</dt>
              <dd>{card.issuer ?? '-'}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Owner</dt>
              <dd>{card.owner ?? 'Unassigned'}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Status</dt>
              <dd>{cardStatusDisplayLabel(card)}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Credit limit</dt>
              <dd>{card.credit_limit_paise ? formatInr(card.credit_limit_paise) : '-'}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Statement day</dt>
              <dd>{card.statement_day ?? '-'}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Due day</dt>
              <dd>{card.due_day}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Annual fee</dt>
              <dd>{card.annual_fee_paise > 0 ? formatInr(card.annual_fee_paise) : 'None'}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Fee renewal</dt>
              <dd>{renewalDetailLabel(card.fee_renewal_month, billingMonth)}</dd>
            </div>
            <div className="cc-detail-item">
              <dt>Fee waiver target</dt>
              <dd>
                {card.fee_waiver_spend_paise
                  ? formatInr(card.fee_waiver_spend_paise)
                  : 'Not set'}
              </dd>
            </div>
            <div className="cc-detail-item cc-detail-notes">
              <dt>Notes</dt>
              <dd>{card.notes?.trim() || 'None'}</dd>
            </div>
          </dl>
        </section>
      </div>
    </Sheet>
  );
}

type CardFieldKey =
  | 'name'
  | 'last4'
  | 'credit_limit'
  | 'statement_day'
  | 'due_day'
  | 'annual_fee'
  | 'fee_waiver_spend';

function CreditCardFormSheet({
  card,
  owners,
  defaultOwner = '',
  returnFocusRef,
  onClose,
  onSaved,
}: {
  card?: CreditCard;
  owners: Owner[];
  defaultOwner?: string;
  returnFocusRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  onSaved: (card: CreditCard) => void;
}) {
  const isEdit = Boolean(card);
  const activeOwners = owners.filter((item) => item.active);
  const initialIssuer = card?.issuer?.trim() ?? '';
  const [name, setName] = useState(card?.name ?? '');
  const [issuerSelect, setIssuerSelect] = useState<string>(() => {
    if (!initialIssuer) return '';
    return isPresetIssuer(initialIssuer) ? initialIssuer : OTHER_ISSUER_OPTION;
  });
  const [customIssuer, setCustomIssuer] = useState<string>(() =>
    initialIssuer && !isPresetIssuer(initialIssuer) ? initialIssuer : '',
  );
  const [last4, setLast4] = useState(card?.last4 ?? '');
  const [owner, setOwner] = useState(() => (card ? (card.owner ?? '') : defaultOwner));
  const ownerTouchedRef = useRef(false);
  useEffect(() => {
    if (isEdit || ownerTouchedRef.current || owner || !defaultOwner) return;
    setOwner(defaultOwner);
  }, [isEdit, owner, defaultOwner]);
  const [creditLimit, setCreditLimit] = useState(
    card?.credit_limit_paise ? paiseToRupeesInput(card.credit_limit_paise) : '',
  );
  const [statementDay, setStatementDay] = useState(
    card?.statement_day ? String(card.statement_day) : '',
  );
  const [dueDay, setDueDay] = useState(card?.due_day ? String(card.due_day) : '');
  const [annualFee, setAnnualFee] = useState(
    card && card.annual_fee_paise > 0 ? paiseToRupeesInput(card.annual_fee_paise) : '',
  );
  const [feeWaiverSpend, setFeeWaiverSpend] = useState(
    card?.fee_waiver_spend_paise ? paiseToRupeesInput(card.fee_waiver_spend_paise) : '',
  );
  const [feeRenewalMonth, setFeeRenewalMonth] = useState(
    card?.fee_renewal_month ? String(card.fee_renewal_month) : '',
  );
  const [statementPassword, setStatementPassword] = useState('');
  const [removePassword, setRemovePassword] = useState(false);
  const [notes, setNotes] = useState(card?.notes ?? '');
  const [status, setStatus] = useState<CreditCardStatus>(card?.status ?? 'active');
  const [errors, setErrors] = useState<FieldErrors<CardFieldKey>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const fieldIds: Record<CardFieldKey, string> = {
    name: 'cc-name',
    last4: 'cc-last4',
    credit_limit: 'cc-limit',
    statement_day: 'cc-stmt-day',
    due_day: 'cc-due-day',
    annual_fee: 'cc-annual-fee',
    fee_waiver_spend: 'cc-waiver-spend',
  };

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setServerError(null);
    const nextErrors: FieldErrors<CardFieldKey> = {};

    const trimmedName = name.trim();
    if (!trimmedName) nextErrors.name = 'Enter a card name.';

    const trimmedLast4 = last4.trim();
    if (trimmedLast4 && !/^\d{4}$/.test(trimmedLast4)) {
      nextErrors.last4 = 'Enter exactly 4 digits or leave blank.';
    }

    let limitPaise: number | null = null;
    if (creditLimit.trim()) {
      limitPaise = rupeesToPaise(creditLimit);
      if (limitPaise === null || limitPaise < 0) {
        nextErrors.credit_limit = 'Enter a valid non-negative amount.';
      }
    }

    let stmtDayNum: number | null = null;
    if (statementDay.trim()) {
      const parsed = Number(statementDay.trim());
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 31) {
        nextErrors.statement_day = 'Enter a day between 1 and 31.';
      } else {
        stmtDayNum = parsed;
      }
    }

    const dueDayNum = Number(dueDay.trim());
    if (!dueDay.trim() || !Number.isInteger(dueDayNum) || dueDayNum < 1 || dueDayNum > 31) {
      nextErrors.due_day = 'Enter a due day between 1 and 31.';
    }

    let feePaise = 0;
    if (annualFee.trim()) {
      const parsed = rupeesToPaise(annualFee);
      if (parsed === null || parsed < 0) {
        nextErrors.annual_fee = 'Enter a valid non-negative amount.';
      } else {
        feePaise = parsed;
      }
    }

    let waiverPaise: number | null = null;
    if (feeWaiverSpend.trim()) {
      waiverPaise = rupeesToPaise(feeWaiverSpend);
      if (waiverPaise === null || waiverPaise < 0) {
        nextErrors.fee_waiver_spend = 'Enter a valid non-negative amount.';
      }
    }

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      focusInvalidField(
        nextErrors,
        [
          'name',
          'last4',
          'credit_limit',
          'statement_day',
          'due_day',
          'annual_fee',
          'fee_waiver_spend',
        ],
        fieldIds,
      );
      return;
    }

    const renewalNum = feeRenewalMonth ? Number(feeRenewalMonth) : null;
    const effectiveIssuer =
      issuerSelect === OTHER_ISSUER_OPTION ? customIssuer.trim() : issuerSelect;
    setBusy(true);
    try {
      if (isEdit && card) {
        const payload: CreditCardUpdateInput = {
          name: trimmedName,
          issuer: effectiveIssuer || null,
          last4: trimmedLast4 || null,
          owner: owner || null,
          credit_limit_paise: limitPaise,
          statement_day: stmtDayNum,
          due_day: dueDayNum,
          annual_fee_paise: feePaise,
          fee_waiver_spend_paise: waiverPaise,
          fee_renewal_month: renewalNum,
          notes: notes.trim() || null,
          status,
        };
        if (removePassword) {
          payload.statement_password = null;
        } else if (statementPassword.trim()) {
          payload.statement_password = statementPassword;
        }
        onSaved(await api.updateCreditCard(card.id, payload));
      } else {
        const payload: CreditCardCreateInput = {
          name: trimmedName,
          issuer: effectiveIssuer || null,
          last4: trimmedLast4 || null,
          owner: owner || null,
          credit_limit_paise: limitPaise,
          statement_day: stmtDayNum,
          due_day: dueDayNum,
          annual_fee_paise: feePaise,
          fee_waiver_spend_paise: waiverPaise,
          fee_renewal_month: renewalNum,
          statement_password: statementPassword.trim() ? statementPassword : null,
          notes: notes.trim() || null,
          status,
        };
        onSaved(await api.createCreditCard(payload));
      }
    } catch (err) {
      setServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormSheet
      open
      title={isEdit ? 'Edit credit card' : 'Add credit card'}
      intro="Never enter a full card number, CVV or PIN. Only last 4 digits and an optional encrypted PDF statement password are stored."
      onClose={onClose}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel={isEdit ? 'Save changes' : 'Add card'}
      busyLabel="Saving…"
      returnFocusRef={returnFocusRef}
      errorSummary={<FormErrorSummary errors={errors} serverError={serverError} />}
    >
      <section className="edit-form-section" aria-labelledby="cc-details-section-title">
        <div className="edit-form-section-head">
          <h3 id="cc-details-section-title" className="serif form-subhead">
            Card details
          </h3>
          <p className="hint">Name the card, choose its issuer, and set billing days.</p>
        </div>
        <div className="form-grid">
          <Field label="Card name" htmlFor={fieldIds.name} error={errors.name}>
            <input
              id={fieldIds.name}
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={120}
              required
              {...invalidFieldProps(fieldIds.name, errors.name)}
            />
          </Field>
          <Field label="Issuer" htmlFor="cc-issuer">
            <select
              id="cc-issuer"
              className="input"
              value={issuerSelect}
              onChange={(event) => {
                const next = event.target.value;
                setIssuerSelect(next);
                if (next !== OTHER_ISSUER_OPTION) {
                  setCustomIssuer('');
                }
              }}
            >
              <option value="">Choose issuer…</option>
              {CREDIT_CARD_ISSUERS.map((bank) => (
                <option key={bank} value={bank}>
                  {bank}
                </option>
              ))}
              <option value={OTHER_ISSUER_OPTION}>Other</option>
            </select>
          </Field>
          {issuerSelect === OTHER_ISSUER_OPTION && (
            <Field label="Custom issuer" htmlFor="cc-issuer-custom" className="span-2">
              <input
                id="cc-issuer-custom"
                className="input"
                type="text"
                value={customIssuer}
                onChange={(event) => setCustomIssuer(event.target.value)}
                maxLength={80}
                placeholder="Enter bank or issuer name"
              />
            </Field>
          )}
          <Field label="Last 4 digits" htmlFor={fieldIds.last4} error={errors.last4}>
            <input
              id={fieldIds.last4}
              className="input"
              type="text"
              inputMode="numeric"
              maxLength={4}
              value={last4}
              onChange={(event) => setLast4(event.target.value.replace(/\D/g, '').slice(0, 4))}
              {...invalidFieldProps(fieldIds.last4, errors.last4)}
            />
          </Field>
          <Field label="Primary holder" htmlFor="cc-owner">
            <select
              id="cc-owner"
              className="input"
              value={owner}
              onChange={(event) => {
                ownerTouchedRef.current = true;
                setOwner(event.target.value);
              }}
            >
              <option value="">Unassigned</option>
              {activeOwners.map((item) => (
                <option key={item.id} value={item.name}>
                  {item.name}
                </option>
              ))}
              {owner && !activeOwners.some((item) => item.name === owner) && (
                <option value={owner}>{owner}</option>
              )}
            </select>
          </Field>
          <Field label="Credit limit (₹)" htmlFor={fieldIds.credit_limit} error={errors.credit_limit}>
            <input
              id={fieldIds.credit_limit}
              className="input"
              type="text"
              inputMode="decimal"
              value={creditLimit}
              onChange={(event) => setCreditLimit(event.target.value)}
              {...invalidFieldProps(fieldIds.credit_limit, errors.credit_limit)}
            />
          </Field>
          <Field label="Status" htmlFor="cc-status">
            <select
              id="cc-status"
              className="input"
              value={status}
              onChange={(event) => setStatus(event.target.value as CreditCardStatus)}
            >
              <option value="active">Active</option>
              <option value="closed">Closed</option>
            </select>
          </Field>
          <Field
            label="Statement day (1 to 31)"
            htmlFor={fieldIds.statement_day}
            error={errors.statement_day}
          >
            <input
              id={fieldIds.statement_day}
              className="input"
              type="number"
              min={1}
              max={31}
              value={statementDay}
              onChange={(event) => setStatementDay(event.target.value)}
              {...invalidFieldProps(fieldIds.statement_day, errors.statement_day)}
            />
          </Field>
          <Field label="Due day (1 to 31)" htmlFor={fieldIds.due_day} error={errors.due_day}>
            <input
              id={fieldIds.due_day}
              className="input"
              type="number"
              min={1}
              max={31}
              required
              value={dueDay}
              onChange={(event) => setDueDay(event.target.value)}
              {...invalidFieldProps(fieldIds.due_day, errors.due_day)}
            />
          </Field>
        </div>
      </section>

      <section className="edit-form-section" aria-labelledby="cc-fee-waiver-section-title">
        <div className="edit-form-section-head">
          <h3 id="cc-fee-waiver-section-title" className="serif form-subhead">
            Annual fee and waiver
          </h3>
          <p className="hint">
            Set the annual fee, the spend target needed to waive it, and the fee renewal month.
          </p>
        </div>
        <div className="form-grid">
          <Field label="Annual fee (₹)" htmlFor={fieldIds.annual_fee} error={errors.annual_fee}>
            <input
              id={fieldIds.annual_fee}
              className="input"
              type="text"
              inputMode="decimal"
              value={annualFee}
              onChange={(event) => setAnnualFee(event.target.value)}
              {...invalidFieldProps(fieldIds.annual_fee, errors.annual_fee)}
            />
          </Field>
          <Field
            label="Fee waiver spend (₹)"
            htmlFor={fieldIds.fee_waiver_spend}
            error={errors.fee_waiver_spend}
          >
            <input
              id={fieldIds.fee_waiver_spend}
              className="input"
              type="text"
              inputMode="decimal"
              value={feeWaiverSpend}
              onChange={(event) => setFeeWaiverSpend(event.target.value)}
              {...invalidFieldProps(fieldIds.fee_waiver_spend, errors.fee_waiver_spend)}
            />
          </Field>
          <Field label="Fee renewal month" htmlFor="cc-renewal-month">
            <select
              id="cc-renewal-month"
              className="input"
              value={feeRenewalMonth}
              onChange={(event) => setFeeRenewalMonth(event.target.value)}
            >
              <option value="">Not set</option>
              {MONTH_NAMES.map((label, index) => (
                <option key={label} value={String(index + 1)}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </section>

      <section className="edit-form-section" aria-labelledby="cc-statement-section-title">
        <div className="edit-form-section-head">
          <h3 id="cc-statement-section-title" className="serif form-subhead">
            Statement access and notes
          </h3>
          <p className="hint">Optional PDF password and any notes about this card.</p>
        </div>
        <div className="form-grid">
          <Field
            label="Statement PDF password"
            htmlFor="cc-stmt-password"
            hint={
              isEdit && card?.has_statement_password
                ? 'Stored encrypted. Leave blank to keep the current password.'
                : 'Optional. Encrypted at rest and revealed only on click.'
            }
          >
            <input
              id="cc-stmt-password"
              className="input"
              type="password"
              autoComplete="new-password"
              disabled={removePassword}
              value={statementPassword}
              onChange={(event) => setStatementPassword(event.target.value)}
            />
            {isEdit && card?.has_statement_password && (
              <label className="cc-checkbox-label">
                <input
                  type="checkbox"
                  checked={removePassword}
                  onChange={(event) => {
                    setRemovePassword(event.target.checked);
                    if (event.target.checked) setStatementPassword('');
                  }}
                />
                <span>Remove saved password</span>
              </label>
            )}
          </Field>
          <Field label="Notes" htmlFor="cc-notes" className="span-2">
            <textarea
              id="cc-notes"
              className="input"
              rows={2}
              maxLength={500}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
            />
          </Field>
        </div>
      </section>
    </FormSheet>
  );
}

interface SplitDraftRow {
  key: string;
  memberLabel: string;
  amount: string;
  reimbursed: boolean;
  note: string;
}

type BillFieldKey = 'statement_amount' | 'due_date' | 'paid_amount' | 'splits';

function PaidViaAppField({
  id,
  customId,
  options,
  value,
  onChange,
  customClassName,
}: {
  id: string;
  customId: string;
  options: readonly string[];
  value: string;
  onChange: (next: string) => void;
  customClassName?: string;
}) {
  const [isOther, setIsOther] = useState(() => {
    const trimmed = value.trim();
    if (!trimmed) return false;
    return !options.some((item) => item.toLowerCase() === trimmed.toLowerCase());
  });

  const matchedOption = options.find(
    (item) => item.toLowerCase() === value.trim().toLowerCase(),
  );
  const selectValue = isOther ? OTHER_PAID_VIA_OPTION : (matchedOption ?? '');

  return (
    <>
      <Field label="Paid via app" htmlFor={id}>
        <select
          id={id}
          className="input"
          value={selectValue}
          onChange={(event) => {
            const next = event.target.value;
            if (next === OTHER_PAID_VIA_OPTION) {
              setIsOther(true);
              if (matchedOption) onChange('');
            } else {
              setIsOther(false);
              onChange(next);
            }
          }}
        >
          <option value="">Not specified</option>
          {options.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
          <option value={OTHER_PAID_VIA_OPTION}>Other</option>
        </select>
      </Field>
      {isOther && (
        <Field label="Custom app name" htmlFor={customId} className={customClassName}>
          <input
            id={customId}
            className="input"
            type="text"
            maxLength={80}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            placeholder="Enter app name (e.g. CRED, CheQ)"
          />
        </Field>
      )}
    </>
  );
}

function BillFormSheet({
  card,
  bill,
  billingMonth,
  owners,
  bankAssets,
  paidViaOptions,
  returnFocusRef,
  onClose,
  onSaved,
}: {
  card: CreditCard;
  bill: CreditCardBill | null;
  billingMonth: string;
  owners: Owner[];
  bankAssets: Asset[];
  paidViaOptions: readonly string[];
  returnFocusRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  onSaved: (bill: CreditCardBill) => void;
}) {
  const defaultDates = defaultBillDates(card, billingMonth);
  const memberChoices = useMemo(() => {
    const names = owners.filter((item) => item.active).map((item) => item.name);
    if (!names.includes('Others')) names.push('Others');
    return names;
  }, [owners]);

  const [statementAmount, setStatementAmount] = useState(
    bill ? paiseToRupeesInput(bill.statement_amount_paise) : '',
  );
  const [statementDate, setStatementDate] = useState(
    bill?.statement_date ?? defaultDates.statementDate ?? '',
  );
  const [dueDate, setDueDate] = useState(bill?.due_date ?? defaultDates.dueDate);
  const [status, setStatus] = useState<CreditCardBillStatus>(bill?.status ?? 'unpaid');
  const [paidAmount, setPaidAmount] = useState(
    bill && bill.paid_amount_paise > 0 ? paiseToRupeesInput(bill.paid_amount_paise) : '',
  );
  const [paidOn, setPaidOn] = useState(bill?.paid_on ?? '');
  const [paidViaApp, setPaidViaApp] = useState(bill?.paid_via_app ?? '');
  const [paidFromAssetId, setPaidFromAssetId] = useState(
    bill?.paid_from_asset_id ? String(bill.paid_from_asset_id) : '',
  );
  const [note, setNote] = useState(bill?.note ?? '');
  const [splits, setSplits] = useState<SplitDraftRow[]>(() =>
    (bill?.splits ?? []).map((split) => ({
      key: `existing-${split.id}`,
      memberLabel: split.member_label,
      amount: paiseToRupeesInput(split.amount_paise),
      reimbursed: split.reimbursed,
      note: split.note ?? '',
    })),
  );
  const [errors, setErrors] = useState<FieldErrors<BillFieldKey>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const statementPaisePreview = rupeesToPaise(statementAmount) ?? 0;
  const splitPaisePreview = splits.map((row) => rupeesToPaise(row.amount) ?? 0);
  const ownPocketPreview = computeOwnPocketPaise(statementPaisePreview, splitPaisePreview);

  const fieldIds: Record<BillFieldKey, string> = {
    statement_amount: 'bill-statement-amount',
    due_date: 'bill-due-date',
    paid_amount: 'bill-paid-amount',
    splits: 'bill-splits-section',
  };

  function addSplitRow() {
    setSplits((current) => [
      ...current,
      {
        key: `new-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        memberLabel: memberChoices[0] ?? 'Others',
        amount: '',
        reimbursed: false,
        note: '',
      },
    ]);
  }

  function updateSplitRow(key: string, patch: Partial<SplitDraftRow>) {
    setSplits((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );
  }

  function removeSplitRow(key: string) {
    setSplits((current) => current.filter((row) => row.key !== key));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setServerError(null);
    const nextErrors: FieldErrors<BillFieldKey> = {};

    const stmtPaise = rupeesToPaise(statementAmount);
    if (stmtPaise === null || stmtPaise < 0) {
      nextErrors.statement_amount = 'Enter a valid non-negative statement amount.';
    }

    if (!dueDate) {
      nextErrors.due_date = 'Enter a due date.';
    }

    let paidPaise: number | null = null;
    if (paidAmount.trim()) {
      paidPaise = rupeesToPaise(paidAmount);
      if (paidPaise === null || paidPaise < 0) {
        nextErrors.paid_amount = 'Enter a valid non-negative paid amount.';
      }
    }

    const splitInputs: CreditCardBillSplitInput[] = [];
    let splitTotal = 0;
    for (const row of splits) {
      const label = row.memberLabel.trim();
      const amountPaise = rupeesToPaise(row.amount);
      if (!label) {
        nextErrors.splits = 'Every split row needs a family member or label.';
        break;
      }
      if (amountPaise === null || amountPaise <= 0) {
        nextErrors.splits = 'Every split row needs an amount greater than 0.';
        break;
      }
      splitTotal += amountPaise;
      splitInputs.push({
        member_label: label,
        amount_paise: amountPaise,
        reimbursed: row.reimbursed,
        note: row.note.trim() || null,
      });
    }

    if (!nextErrors.splits && stmtPaise !== null && splitTotal > stmtPaise) {
      nextErrors.splits = 'Split total cannot exceed the statement amount.';
    }

    if (!nextErrors.statement_amount && !nextErrors.paid_amount) {
      const stmt = stmtPaise ?? 0;
      const checkedStatus: CreditCardBillStatus = stmt === 0 ? 'paid' : status;
      const paid = paidPaise ?? (checkedStatus === 'paid' ? stmt : 0);
      if (checkedStatus === 'unpaid' && paid > 0) {
        nextErrors.paid_amount = 'Choose Partial or Paid to record a paid amount.';
      } else if (checkedStatus === 'partial' && (paid <= 0 || paid >= stmt)) {
        nextErrors.paid_amount = 'Partial payments must be above 0 and below the statement amount.';
      } else if (checkedStatus === 'paid' && paid < stmt) {
        nextErrors.paid_amount = 'Paid bills need a paid amount equal to the statement amount.';
      }
    }

    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      focusInvalidField(
        nextErrors,
        ['statement_amount', 'due_date', 'splits', 'paid_amount'],
        fieldIds,
      );
      return;
    }

    const effectiveStmtPaise = stmtPaise ?? 0;
    const effectiveStatus: CreditCardBillStatus =
      effectiveStmtPaise === 0 ? 'paid' : status;

    setBusy(true);
    try {
      const saved = await api.upsertCreditCardBill(card.id, billingMonth, {
        statement_amount_paise: effectiveStmtPaise,
        statement_date: statementDate || null,
        due_date: dueDate || null,
        status: effectiveStatus,
        paid_amount_paise:
          paidPaise !== null
            ? paidPaise
            : effectiveStatus === 'paid'
              ? effectiveStmtPaise
              : 0,
        paid_on: paidOn || null,
        paid_via_app: paidViaApp.trim() || null,
        paid_from_asset_id: paidFromAssetId ? Number(paidFromAssetId) : null,
        note: note.trim() || null,
        splits: splitInputs,
      });
      onSaved(saved);
    } catch (err) {
      setServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormSheet
      open
      title={bill ? `Edit bill: ${card.name}` : `Enter bill: ${card.name}`}
      eyebrow={`Billing month ${formatMonth(billingMonth)}`}
      onClose={onClose}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Save bill"
      busyLabel="Saving…"
      returnFocusRef={returnFocusRef}
      errorSummary={<FormErrorSummary errors={errors} serverError={serverError} />}
    >
      <div className="form-grid-2">
        <Field
          label="Statement amount (₹)"
          htmlFor={fieldIds.statement_amount}
          error={errors.statement_amount}
        >
          <input
            id={fieldIds.statement_amount}
            className="input"
            type="text"
            inputMode="decimal"
            required
            value={statementAmount}
            onChange={(event) => setStatementAmount(event.target.value)}
            {...invalidFieldProps(fieldIds.statement_amount, errors.statement_amount)}
          />
        </Field>
        <Field label="Status" htmlFor="bill-status">
          <select
            id="bill-status"
            className="input"
            value={status}
            onChange={(event) => {
              const nextStatus = event.target.value as CreditCardBillStatus;
              setStatus(nextStatus);
              if (nextStatus === 'unpaid') {
                setPaidAmount('0');
              } else if (nextStatus === 'paid') {
                setPaidAmount(statementAmount);
              }
            }}
          >
            <option value="unpaid">Unpaid</option>
            <option value="partial">Partial</option>
            <option value="paid">Paid</option>
          </select>
        </Field>
      </div>

      <div className="form-grid-2">
        <Field label="Statement date" htmlFor="bill-stmt-date">
          <input
            id="bill-stmt-date"
            className="input"
            type="date"
            value={statementDate}
            onChange={(event) => setStatementDate(event.target.value)}
          />
        </Field>
        <Field label="Due date" htmlFor={fieldIds.due_date} error={errors.due_date}>
          <input
            id={fieldIds.due_date}
            className="input"
            type="date"
            required
            value={dueDate}
            onChange={(event) => setDueDate(event.target.value)}
            {...invalidFieldProps(fieldIds.due_date, errors.due_date)}
          />
        </Field>
      </div>

      <fieldset id={fieldIds.splits} className="cc-splits-fieldset" tabIndex={-1}>
        <legend className="field-label">Bill splits</legend>
        {errors.splits && (
          <p className="hint field-error" role="alert">
            {errors.splits}
          </p>
        )}
        {splits.length === 0 ? (
          <p className="hint">
            No splits added. The full statement amount counts as Own pocket.
          </p>
        ) : (
          <div className="cc-split-editor-rows">
            {splits.map((row, index) => (
              <div key={row.key} className="cc-split-editor-row">
                <div className="cc-split-editor-grid">
                  <select
                    className="input"
                    aria-label={`Split ${index + 1} member`}
                    value={row.memberLabel}
                    onChange={(event) =>
                      updateSplitRow(row.key, { memberLabel: event.target.value })
                    }
                  >
                    {memberChoices.map((choice) => (
                      <option key={choice} value={choice}>
                        {choice}
                      </option>
                    ))}
                    {!memberChoices.includes(row.memberLabel) && row.memberLabel && (
                      <option value={row.memberLabel}>{row.memberLabel}</option>
                    )}
                  </select>
                  <input
                    className="input"
                    type="text"
                    inputMode="decimal"
                    aria-label={`Split ${index + 1} amount in rupees`}
                    placeholder="Amount (₹)"
                    value={row.amount}
                    onChange={(event) =>
                      updateSplitRow(row.key, { amount: event.target.value })
                    }
                  />
                </div>
                <div className="cc-split-editor-actions">
                  <label className="cc-checkbox-label">
                    <input
                      type="checkbox"
                      checked={row.reimbursed}
                      onChange={(event) =>
                        updateSplitRow(row.key, { reimbursed: event.target.checked })
                      }
                    />
                    <span>Reimbursed</span>
                  </label>
                  <button
                    type="button"
                    className="lnk-btn small"
                    aria-label={`Remove split ${index + 1}`}
                    onClick={() => removeSplitRow(row.key)}
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        <div className="cc-split-editor-footer">
          <button type="button" className="btn-quiet btn-sm" onClick={addSplitRow}>
            <IconPlus size={14} /> Add split
          </button>
          <span
            className={`cc-own-pocket-preview fig${ownPocketPreview < 0 ? ' upcoming-overdue-text' : ''}`}
          >
            Own pocket: {formatInr(ownPocketPreview)}
          </span>
        </div>
      </fieldset>

      <div className="form-grid-2">
        <Field label="Paid amount (₹)" htmlFor={fieldIds.paid_amount} error={errors.paid_amount}>
          <input
            id={fieldIds.paid_amount}
            className="input"
            type="text"
            inputMode="decimal"
            value={paidAmount}
            onChange={(event) => setPaidAmount(event.target.value)}
            {...invalidFieldProps(fieldIds.paid_amount, errors.paid_amount)}
          />
        </Field>
        <Field label="Paid on" htmlFor="bill-paid-on">
          <input
            id="bill-paid-on"
            className="input"
            type="date"
            value={paidOn}
            onChange={(event) => setPaidOn(event.target.value)}
          />
        </Field>
      </div>

      <div className="form-grid-2">
        <PaidViaAppField
          id="bill-paid-via"
          customId="bill-paid-via-custom"
          options={paidViaOptions}
          value={paidViaApp}
          onChange={setPaidViaApp}
          customClassName="span-2"
        />
        <Field label="Bank account (optional)" htmlFor="bill-bank-asset">
          <select
            id="bill-bank-asset"
            className="input"
            value={paidFromAssetId}
            onChange={(event) => setPaidFromAssetId(event.target.value)}
          >
            <option value="">None linked</option>
            {bankAssets.map((asset) => (
              <option key={asset.id} value={String(asset.id)}>
                {asset.name}
              </option>
            ))}
          </select>
        </Field>
      </div>

      <Field label="Note" htmlFor="bill-note">
        <textarea
          id="bill-note"
          className="input"
          rows={2}
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </Field>
    </FormSheet>
  );
}

type PayFieldKey = 'paid_amount';

function MarkPaidSheet({
  card,
  bill,
  bankAssets,
  paidViaOptions,
  returnFocusRef,
  onClose,
  onSaved,
}: {
  card: CreditCard;
  bill: CreditCardBill;
  bankAssets: Asset[];
  paidViaOptions: readonly string[];
  returnFocusRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  onSaved: (bill: CreditCardBill) => void;
}) {
  const remainingPaise = billUnpaidPaise(bill);
  const [paidAmount, setPaidAmount] = useState(
    paiseToRupeesInput(remainingPaise > 0 ? remainingPaise : bill.statement_amount_paise),
  );
  const [paidOn, setPaidOn] = useState(todayKolkata());
  const [paidViaApp, setPaidViaApp] = useState(bill.paid_via_app ?? '');
  const [paidFromAssetId, setPaidFromAssetId] = useState(
    bill.paid_from_asset_id ? String(bill.paid_from_asset_id) : '',
  );
  const [errors, setErrors] = useState<FieldErrors<PayFieldKey>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const fieldIds: Record<PayFieldKey, string> = {
    paid_amount: 'pay-amount',
  };

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setServerError(null);
    const nextErrors: FieldErrors<PayFieldKey> = {};
    const amountPaise = rupeesToPaise(paidAmount);
    if (amountPaise === null || amountPaise <= 0) {
      nextErrors.paid_amount = 'Enter a payment amount greater than 0.';
    } else if (amountPaise > remainingPaise) {
      nextErrors.paid_amount = `Payment cannot exceed the remaining ${formatInr(remainingPaise)}.`;
    }
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      focusInvalidField(nextErrors, ['paid_amount'], fieldIds);
      return;
    }

    const cumulativePaidPaise = bill.paid_amount_paise + (amountPaise ?? 0);
    setBusy(true);
    try {
      const saved = await api.markCreditCardBillPaid(bill.id, {
        paid_amount_paise: cumulativePaidPaise,
        paid_on: paidOn || null,
        paid_via_app: paidViaApp.trim() || null,
        paid_from_asset_id: paidFromAssetId ? Number(paidFromAssetId) : null,
      });
      onSaved(saved);
    } catch (err) {
      setServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormSheet
      open
      title={`Mark paid: ${card.name}`}
      eyebrow={`Billing month ${formatMonth(bill.billing_month)} · Statement ${formatInr(bill.statement_amount_paise)}`}
      onClose={onClose}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Confirm payment"
      busyLabel="Saving…"
      returnFocusRef={returnFocusRef}
      errorSummary={<FormErrorSummary errors={errors} serverError={serverError} />}
    >
      <div className="form-grid-2">
        <Field
          label="Payment amount (₹)"
          htmlFor={fieldIds.paid_amount}
          error={errors.paid_amount}
          hint={
            bill.paid_amount_paise > 0
              ? `Already paid: ${formatInr(bill.paid_amount_paise)}`
              : undefined
          }
        >
          <input
            id={fieldIds.paid_amount}
            className="input"
            type="text"
            inputMode="decimal"
            required
            value={paidAmount}
            onChange={(event) => setPaidAmount(event.target.value)}
            {...invalidFieldProps(fieldIds.paid_amount, errors.paid_amount)}
          />
        </Field>
        <Field label="Paid on" htmlFor="pay-on">
          <input
            id="pay-on"
            className="input"
            type="date"
            value={paidOn}
            onChange={(event) => setPaidOn(event.target.value)}
          />
        </Field>
      </div>

      <PaidViaAppField
        id="pay-via-app"
        customId="pay-via-app-custom"
        options={paidViaOptions}
        value={paidViaApp}
        onChange={setPaidViaApp}
      />

      <Field
        label="Bank account (optional)"
        htmlFor="pay-bank-asset"
        hint="Optionally record which bank account paid this bill."
      >
        <select
          id="pay-bank-asset"
          className="input"
          value={paidFromAssetId}
          onChange={(event) => setPaidFromAssetId(event.target.value)}
        >
          <option value="">None linked</option>
          {bankAssets.map((asset) => (
            <option key={asset.id} value={String(asset.id)}>
              {asset.name}
            </option>
          ))}
        </select>
      </Field>
    </FormSheet>
  );
}
