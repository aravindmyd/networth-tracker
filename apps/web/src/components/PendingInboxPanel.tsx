import { useCallback, useEffect, useState } from 'react';
import {
  api,
  errorMessage,
  type ExpenseCategory,
  type PendingConfirmInput,
  type PendingTransaction,
  type PendingTransactionDirection,
  type PendingTransactionStatus,
} from '../api';
import { EXPENSE_PAYMENT_OPTIONS, PAYMENT_METHOD_LABELS } from '../expenses';
import { formatInr, formatShortDate, paiseToRupeesInput, rupeesToPaise } from '../format';
import { INCOME_CATEGORY_OPTIONS } from '../income';
import { EmptyState, ErrorNote, Loading, Notice, Tabs } from './ui';

type FilterStatus = PendingTransactionStatus;

const MATCH_KIND_LABELS: Record<'expense' | 'loan_payment' | 'recurring_expense', string> = {
  expense: 'Expense',
  loan_payment: 'Loan payment',
  recurring_expense: 'Recurring bill',
};

const STATUS_FILTER_OPTIONS: { value: FilterStatus; label: string }[] = [
  { value: 'pending', label: 'Pending' },
  { value: 'confirmed', label: 'Confirmed' },
  { value: 'ignored', label: 'Ignored' },
];

interface DraftState {
  direction: PendingTransactionDirection;
  merchant: string;
  amount: string;
  occurredOn: string;
  categoryId: string;
  incomeCategory: string;
  owner: string;
  paymentMethod: string;
  note: string;
}

function buildDraft(item: PendingTransaction, defaultOwner: string): DraftState {
  return {
    direction: item.direction,
    merchant: item.merchant,
    amount: paiseToRupeesInput(item.amount_paise),
    occurredOn: item.occurred_on,
    categoryId: item.suggested_category_id ? String(item.suggested_category_id) : '',
    incomeCategory: 'other',
    owner: defaultOwner,
    paymentMethod: item.payment_method || 'upi',
    note: '',
  };
}

export function PendingInboxPanel({
  categories,
  owners,
  defaultOwner,
  onResolved,
  onPendingCountChange,
}: {
  categories: ExpenseCategory[];
  owners: string[];
  defaultOwner: string;
  onResolved: () => void;
  onPendingCountChange: (count: number) => void;
}) {
  const [statusFilter, setStatusFilter] = useState<FilterStatus>('pending');
  const [items, setItems] = useState<PendingTransaction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [ignoringAll, setIgnoringAll] = useState(false);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [snippetIds, setSnippetIds] = useState<Record<number, boolean>>({});
  const [drafts, setDrafts] = useState<Record<number, DraftState>>({});

  const load = useCallback(
    async (filter: FilterStatus) => {
      setLoading(true);
      setError(null);
      try {
        const list = await api.listPendingTransactions(filter);
        setItems(list);
        if (filter === 'pending') {
          onPendingCountChange(list.length);
        }
      } catch (err) {
        setError(errorMessage(err));
      } finally {
        setLoading(false);
      }
    },
    [onPendingCountChange],
  );

  useEffect(() => {
    void load(statusFilter);
  }, [load, statusFilter]);

  function ensureDraft(item: PendingTransaction): DraftState {
    return drafts[item.id] ?? buildDraft(item, defaultOwner);
  }

  function updateDraft(item: PendingTransaction, patch: Partial<DraftState>) {
    setDrafts((prev) => ({
      ...prev,
      [item.id]: {
        ...(prev[item.id] ?? buildDraft(item, defaultOwner)),
        ...patch,
      },
    }));
  }

  function toggleEdit(item: PendingTransaction) {
    if (expandedId === item.id) {
      setExpandedId(null);
      return;
    }
    setDrafts((prev) => ({
      ...prev,
      [item.id]: prev[item.id] ?? buildDraft(item, defaultOwner),
    }));
    setExpandedId(item.id);
  }

  function toggleSnippet(id: number) {
    setSnippetIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  async function handleConfirm(item: PendingTransaction) {
    if (busyId !== null) return;
    const draft = drafts[item.id];
    const payload: PendingConfirmInput = {};
    if (draft) {
      const trimmedMerchant = draft.merchant.trim();
      if (!trimmedMerchant) {
        setError('Label cannot be empty.');
        return;
      }
      const parsedPaise = rupeesToPaise(draft.amount);
      if (parsedPaise === null || parsedPaise <= 0) {
        setError('Enter a valid positive amount.');
        return;
      }
      payload.direction = draft.direction;
      payload.merchant = trimmedMerchant;
      payload.amount_paise = parsedPaise;
      payload.occurred_on = draft.occurredOn;
      payload.owner = draft.owner || null;
      payload.payment_method = draft.paymentMethod;
      payload.note = draft.note.trim() || null;
      if (draft.direction === 'debit') {
        payload.category_id = draft.categoryId ? Number(draft.categoryId) : null;
      } else {
        payload.income_category = draft.incomeCategory || 'other';
      }
    } else if (defaultOwner) {
      payload.owner = defaultOwner;
    }

    setBusyId(item.id);
    setError(null);
    setNotice(null);
    try {
      const result = await api.confirmPendingTransaction(item.id, payload);
      const createdKind =
        result.expense_id !== null && result.expense_id !== undefined
          ? 'expense'
          : 'income entry';
      setNotice(`Confirmed "${item.merchant}" and logged as ${createdKind}.`);
      setExpandedId((curr) => (curr === item.id ? null : curr));
      setItems((prev) => {
        const next = prev.filter((row) => row.id !== item.id);
        if (statusFilter === 'pending') onPendingCountChange(next.length);
        return next;
      });
      onResolved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleIgnore(item: PendingTransaction) {
    if (busyId !== null) return;
    setBusyId(item.id);
    setError(null);
    setNotice(null);
    try {
      await api.ignorePendingTransaction(item.id);
      setNotice(`Ignored "${item.merchant}". Raw snippet cleared.`);
      setExpandedId((curr) => (curr === item.id ? null : curr));
      setItems((prev) => {
        const next = prev.filter((row) => row.id !== item.id);
        if (statusFilter === 'pending') onPendingCountChange(next.length);
        return next;
      });
      onResolved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleIgnoreAll() {
    if (ignoringAll || busyId !== null || items.length === 0) return;
    setIgnoringAll(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.ignoreAllPendingTransactions();
      const count = result.ignored_count;
      setNotice(
        `Ignored ${count} pending ${count === 1 ? 'item' : 'items'}. Raw snippets cleared.`,
      );
      setExpandedId(null);
      setItems([]);
      onPendingCountChange(0);
      onResolved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setIgnoringAll(false);
    }
  }

  return (
    <section id="pending-inbox" className="section" aria-label="Pending transaction inbox">
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '0.75rem',
          flexWrap: 'wrap',
          marginBottom: '1rem',
        }}
      >
        <Tabs
          label="Inbox status"
          variant="pills"
          value={statusFilter}
          options={STATUS_FILTER_OPTIONS}
          onChange={(next) => {
            setNotice(null);
            setError(null);
            setStatusFilter(next);
          }}
        />
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
          {statusFilter === 'pending' && items.length > 0 && (
            <button
              type="button"
              className="btn-quiet"
              onClick={() => void handleIgnoreAll()}
              disabled={loading || ignoringAll || busyId !== null}
              style={{ minHeight: '40px' }}
            >
              {ignoringAll ? 'Ignoring...' : 'Ignore all'}
            </button>
          )}
          <button
            type="button"
            className="btn-quiet"
            onClick={() => void load(statusFilter)}
            disabled={loading || ignoringAll}
            style={{ minHeight: '40px' }}
          >
            Refresh
          </button>
        </div>
      </div>

      {error && <ErrorNote message={error} />}
      {notice && <Notice>{notice}</Notice>}

      {loading && <Loading label="Loading inbox items..." />}

      {!loading && items.length === 0 && (
        <EmptyState
          title={
            statusFilter === 'pending'
              ? 'Inbox is clear'
              : `No ${statusFilter} transactions yet`
          }
        >
          {statusFilter === 'pending'
            ? 'Enable read-only IMAP polling via WT_IMAP_* in Settings, or forward SMS alerts to POST /api/v1/ingest/message.'
            : 'Items you review from the Pending tab will appear here without stored message snippets.'}
        </EmptyState>
      )}

      {!loading && items.length > 0 && (
        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '0.75rem',
          }}
        >
          {items.map((item) => {
            const isEditing = expandedId === item.id;
            const showSnippet = Boolean(snippetIds[item.id]);
            const draft = ensureDraft(item);
            const effectiveDirection = isEditing ? draft.direction : item.direction;
            const isCredit = effectiveDirection === 'credit';
            const isBusy = busyId === item.id || ignoringAll;

            return (
              <article
                key={item.id}
                className="panel"
                style={{
                  padding: '0.9rem 1rem',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-md, 10px)',
                  background: 'var(--surface)',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    justifyContent: 'space-between',
                    gap: '0.75rem',
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ minWidth: 0, flex: '1 1 220px' }}>
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '0.4rem',
                        flexWrap: 'wrap',
                        marginBottom: '0.35rem',
                      }}
                    >
                      {item.bank && <span className="badge">{item.bank}</span>}
                      <span
                        className={`badge ${isCredit ? 'badge-success' : 'badge-danger'}`}
                      >
                        {isCredit ? 'Credit' : 'Debit'}
                      </span>
                      <span className="badge">
                        {item.confidence === 'high'
                          ? 'High conf.'
                          : item.confidence === 'low'
                            ? 'Low conf.'
                            : 'Medium conf.'}
                      </span>
                      <span className="muted" style={{ fontSize: '0.82rem' }}>
                        {item.source === 'sms' ? 'SMS' : 'Email'}
                      </span>
                      {item.raw_snippet?.startsWith('[Converted from USD ') && (
                        <span
                          className="tag"
                          title={item.raw_snippet.match(/^\[([^\]]+)\]/)?.[1] ?? 'Converted from USD'}
                        >
                          {item.raw_snippet.match(/USD \$[0-9.]+/)?.[0] ?? 'USD'} to INR
                        </span>
                      )}
                    </div>

                    <div
                      style={{
                        fontWeight: 600,
                        fontSize: '1rem',
                        color: 'var(--ink)',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      {item.merchant}
                    </div>

                    {(item.subject || item.sender) && (
                      <div
                        className="muted"
                        style={{
                          fontSize: '0.82rem',
                          marginTop: '0.18rem',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: '0.1rem',
                          minWidth: 0,
                        }}
                      >
                        {item.subject && (
                          <span
                            title={item.subject}
                            style={{
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              maxWidth: '100%',
                            }}
                          >
                            {item.subject}
                          </span>
                        )}
                        {item.sender && (
                          <span
                            title={item.sender}
                            style={{
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              maxWidth: '100%',
                              fontSize: '0.78rem',
                            }}
                          >
                            From: {item.sender}
                          </span>
                        )}
                      </div>
                    )}

                    <div
                      className="muted"
                      style={{
                        fontSize: '0.84rem',
                        marginTop: '0.2rem',
                        display: 'flex',
                        flexWrap: 'wrap',
                        gap: '0.6rem',
                      }}
                    >
                      <span>{formatShortDate(item.occurred_on)}</span>
                      <span>
                        {PAYMENT_METHOD_LABELS[item.payment_method as keyof typeof PAYMENT_METHOD_LABELS] ??
                          item.payment_method}
                      </span>
                      {item.account_hint && <span className="fig">•••• {item.account_hint}</span>}
                    </div>

                    {item.status === 'pending' &&
                      item.possible_matches &&
                      item.possible_matches.length > 0 && (
                        <div
                          role="note"
                          aria-label="Possible duplicate matches"
                          style={{
                            marginTop: '0.5rem',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '0.25rem',
                            padding: '0.45rem 0.65rem',
                            borderRadius: '6px',
                            border: '1px solid var(--warning-border)',
                            background: 'var(--warning-soft)',
                            color: 'var(--warning)',
                            fontSize: '0.82rem',
                            lineHeight: 1.35,
                          }}
                        >
                          {item.possible_matches.map((match) => {
                            const kindLabel = MATCH_KIND_LABELS[match.kind] ?? match.kind;
                            const absDiff = Math.abs(match.delta_paise);
                            const diffText =
                              absDiff === 0
                                ? 'exact amount'
                                : `${formatInr(absDiff)} diff`;
                            return (
                              <div
                                key={`${match.kind}-${match.id}`}
                                style={{ overflowWrap: 'anywhere' }}
                              >
                                <strong>Possible duplicate:</strong> {kindLabel} ·{' '}
                                {match.label} ·{' '}
                                <span className="fig">{formatInr(match.amount_paise)}</span>{' '}
                                ({diffText}, {formatShortDate(match.match_date)})
                              </div>
                            );
                          })}
                        </div>
                      )}
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      alignItems: 'flex-end',
                      gap: '0.5rem',
                    }}
                  >
                    <div
                      className="fig"
                      style={{
                        fontSize: '1.08rem',
                        fontWeight: 600,
                        color: isCredit ? 'var(--positive, var(--ink))' : 'var(--ink)',
                      }}
                    >
                      {isCredit ? '+' : '-'}
                      {formatInr(item.amount_paise)}
                    </div>

                    {item.status === 'pending' && (
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '0.45rem',
                          flexWrap: 'wrap',
                          justifyContent: 'flex-end',
                        }}
                      >
                        <button
                          type="button"
                          className="btn-quiet"
                          onClick={() => toggleEdit(item)}
                          disabled={isBusy}
                          style={{ minHeight: '40px' }}
                        >
                          {isEditing ? 'Hide edit' : 'Edit'}
                        </button>
                        <button
                          type="button"
                          className="btn-quiet"
                          onClick={() => void handleIgnore(item)}
                          disabled={isBusy}
                          style={{ minHeight: '40px' }}
                        >
                          Ignore
                        </button>
                        <button
                          type="button"
                          className="btn"
                          onClick={() => void handleConfirm(item)}
                          disabled={isBusy}
                          style={{ minHeight: '40px' }}
                        >
                          {isBusy ? 'Saving...' : 'Confirm'}
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                {item.raw_snippet && (
                  <div style={{ marginTop: '0.6rem' }}>
                    <button
                      type="button"
                      className="btn-quiet"
                      onClick={() => toggleSnippet(item.id)}
                      style={{
                        padding: '0.25rem 0.5rem',
                        fontSize: '0.82rem',
                        minHeight: '36px',
                      }}
                    >
                      {showSnippet ? 'Hide snippet' : 'Show snippet'}
                    </button>
                    {showSnippet && (
                      <p
                        className="muted"
                        style={{
                          marginTop: '0.35rem',
                          padding: '0.55rem 0.7rem',
                          background: 'var(--bg-subtle, var(--surface))',
                          border: '1px solid var(--line)',
                          borderRadius: '6px',
                          fontSize: '0.82rem',
                          overflowWrap: 'anywhere',
                        }}
                      >
                        {item.raw_snippet}
                      </p>
                    )}
                  </div>
                )}

                {isEditing && item.status === 'pending' && (
                  <div
                    className="form-grid"
                    style={{
                      marginTop: '0.85rem',
                      paddingTop: '0.85rem',
                      borderTop: '1px solid var(--line)',
                    }}
                  >
                    <label className="field">
                      <span className="field-label">Direction</span>
                      <select
                        className="input"
                        value={draft.direction}
                        onChange={(e) =>
                          updateDraft(item, {
                            direction: e.target.value as PendingTransactionDirection,
                          })
                        }
                      >
                        <option value="debit">Debit (Expense)</option>
                        <option value="credit">Credit (Income)</option>
                      </select>
                    </label>
                    <label className="field">
                      <span className="field-label">Merchant / label</span>
                      <input
                        className="input"
                        type="text"
                        value={draft.merchant}
                        onChange={(e) => updateDraft(item, { merchant: e.target.value })}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Amount (INR)</span>
                      <input
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={draft.amount}
                        onChange={(e) => updateDraft(item, { amount: e.target.value })}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Date</span>
                      <input
                        className="input"
                        type="date"
                        value={draft.occurredOn}
                        onChange={(e) => updateDraft(item, { occurredOn: e.target.value })}
                      />
                    </label>
                    {isCredit ? (
                      <label className="field">
                        <span className="field-label">Income category</span>
                        <select
                          className="input"
                          value={draft.incomeCategory}
                          onChange={(e) =>
                            updateDraft(item, { incomeCategory: e.target.value })
                          }
                        >
                          {INCOME_CATEGORY_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    ) : (
                      <label className="field">
                        <span className="field-label">Expense category</span>
                        <select
                          className="input"
                          value={draft.categoryId}
                          onChange={(e) => updateDraft(item, { categoryId: e.target.value })}
                        >
                          <option value="">Uncategorized</option>
                          {categories.map((cat) => (
                            <option key={cat.id} value={String(cat.id)}>
                              {cat.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    <label className="field">
                      <span className="field-label">Payment method</span>
                      <select
                        className="input"
                        value={draft.paymentMethod}
                        onChange={(e) =>
                          updateDraft(item, { paymentMethod: e.target.value })
                        }
                      >
                        {EXPENSE_PAYMENT_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    {owners.length > 0 && (
                      <label className="field">
                        <span className="field-label">Owner</span>
                        <select
                          className="input"
                          value={draft.owner}
                          onChange={(e) => updateDraft(item, { owner: e.target.value })}
                        >
                          <option value="">Shared</option>
                          {owners.map((name) => (
                            <option key={name} value={name}>
                              {name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
