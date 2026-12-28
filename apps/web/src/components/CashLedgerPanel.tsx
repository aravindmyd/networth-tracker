import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api, errorMessage, type Asset } from '../api';
import { formatInr, formatShortDate, rupeesToPaise } from '../format';
import type { CashLedgerSummaryOut } from '../generated/api';
import { ConfirmPanel } from './ConfirmPanel';
import { ErrorNote, Field, Notice } from './ui';

type CashTransactionKind = 'opening' | 'deposit' | 'withdrawal' | 'interest' | 'adjustment';

const KIND_OPTIONS: { value: CashTransactionKind; label: string }[] = [
  { value: 'opening', label: 'Opening balance' },
  { value: 'deposit', label: 'Deposit' },
  { value: 'withdrawal', label: 'Withdrawal' },
  { value: 'interest', label: 'Interest' },
  { value: 'adjustment', label: 'Adjustment (+/-)' },
];

const KIND_LABEL: Record<string, string> = {
  opening: 'Opening',
  deposit: 'Deposit',
  withdrawal: 'Withdrawal',
  interest: 'Interest',
  adjustment: 'Adjustment',
};

export function CashLedgerPanel({
  asset,
  onAssetChanged,
}: {
  asset: Asset;
  onAssetChanged: () => void;
}) {
  const [ledger, setLedger] = useState<CashLedgerSummaryOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [kindFilter, setKindFilter] = useState('');
  const [kind, setKind] = useState<CashTransactionKind>('deposit');
  const [amount, setAmount] = useState('');
  const [onDate, setOnDate] = useState('');
  const [counterparty, setCounterparty] = useState('');
  const [note, setNote] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api.listCashTransactions(
        asset.id,
        kindFilter ? { kind: kindFilter } : {},
      );
      setLedger(data);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [asset.id, kindFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const raw = amount.trim();
    const isNegative = raw.startsWith('-');
    const parsedAbs = rupeesToPaise(isNegative ? raw.slice(1) : raw);
    if (parsedAbs === null || (parsedAbs === 0 && kind !== 'adjustment') || parsedAbs === 0) {
      setError('Enter a non-zero amount in rupees.');
      return;
    }
    if (isNegative && kind !== 'adjustment') {
      setError('Only adjustments accept negative amounts. Use Withdrawal to subtract money.');
      return;
    }
    const amountPaise = isNegative ? -parsedAbs : parsedAbs;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.addCashTransaction(asset.id, {
        kind,
        amount_paise: amountPaise,
        ...(onDate ? { on: onDate } : {}),
        ...(counterparty.trim() ? { counterparty: counterparty.trim() } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      setAmount('');
      setCounterparty('');
      setNote('');
      setNotice('Transaction recorded and balance updated.');
      await load();
      onAssetChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(entryId: number) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteCashTransaction(asset.id, entryId);
      setConfirmDeleteId(null);
      setNotice('Transaction removed and balance recalculated.');
      await load();
      onAssetChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section card" style={{ padding: 'var(--card-pad-y) var(--card-pad-x)' }}>
      <h2 className="serif">Cash transaction ledger</h2>
      <p className="section-intro muted">
        Record deposits, withdrawals, interest, or adjustments to keep this balance reconciled.
      </p>
      {error && <ErrorNote message={error} />}
      {notice && <Notice>{notice}</Notice>}

      <form className="form" onSubmit={handleAdd} noValidate style={{ marginBottom: 'var(--space-5)' }}>
        <div className="form-grid">
          <Field label="Type" htmlFor="cash-tx-kind">
            <select
              id="cash-tx-kind"
              className="input"
              value={kind}
              onChange={(event) => setKind(event.target.value as CashTransactionKind)}
            >
              {KIND_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Amount (₹)" htmlFor="cash-tx-amount">
            <input
              id="cash-tx-amount"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder={kind === 'adjustment' ? 'e.g. -250 or 500' : 'e.g. 10000'}
              autoComplete="off"
            />
          </Field>
          <Field label="Date" htmlFor="cash-tx-date">
            <input
              id="cash-tx-date"
              className="input"
              type="date"
              value={onDate}
              onChange={(event) => setOnDate(event.target.value)}
            />
          </Field>
          <Field label="Counterparty" htmlFor="cash-tx-counterparty">
            <input
              id="cash-tx-counterparty"
              className="input"
              type="text"
              value={counterparty}
              onChange={(event) => setCounterparty(event.target.value)}
              placeholder="Optional"
            />
          </Field>
        </div>
        <Field label="Note" htmlFor="cash-tx-note">
          <input
            id="cash-tx-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional"
          />
        </Field>
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : 'Add transaction'}
          </button>
        </div>
      </form>

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 'var(--space-3)' }}>
        <p className="muted" style={{ margin: 0 }}>
          Reconciled balance:{' '}
          <strong className="fig">{formatInr(ledger?.balance_paise ?? asset.current_value_paise)}</strong>
        </p>
        <select
          className="input"
          aria-label="Filter transactions by type"
          value={kindFilter}
          onChange={(event) => setKindFilter(event.target.value)}
          style={{ width: 'auto' }}
        >
          <option value="">All types</option>
          {KIND_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      {loading ? (
        <p className="muted">Loading transactions…</p>
      ) : !ledger || ledger.entries.length === 0 ? (
        <p className="muted">No transactions recorded yet.</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Type</th>
                <th scope="col">Details</th>
                <th scope="col" className="num">Amount</th>
                <th scope="col" className="cell-actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              {ledger.entries.map((entry) => {
                const isDebit = entry.kind === 'withdrawal' || entry.amount_paise < 0;
                return (
                  <tr key={entry.id}>
                    <td className="fig">{formatShortDate(entry.on)}</td>
                    <td>{KIND_LABEL[entry.kind] ?? entry.kind}</td>
                    <td>
                      {entry.counterparty || entry.note ? (
                        <>
                          {entry.counterparty && <span>{entry.counterparty}</span>}
                          {entry.counterparty && entry.note && ' · '}
                          {entry.note && <span className="muted">{entry.note}</span>}
                        </>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className={`num fig ${isDebit ? 'loss' : 'gain'}`}>
                      {isDebit ? '−' : '+'}
                      {formatInr(Math.abs(entry.amount_paise))}
                    </td>
                    <td className="cell-actions">
                      <button
                        type="button"
                        className="btn-outline btn-sm danger"
                        disabled={busy}
                        onClick={() => setConfirmDeleteId(entry.id)}
                      >
                        Remove
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {confirmDeleteId !== null && (
        <ConfirmPanel
          title="Remove transaction?"
          headingLevel={3}
          busy={busy}
          onCancel={() => setConfirmDeleteId(null)}
        >
          <p className="muted">This deletes the entry and recalculates the reconciled balance.</p>
          <div className="form-actions">
            <button
              type="button"
              className="btn-outline danger"
              disabled={busy}
              onClick={() => void handleDelete(confirmDeleteId)}
            >
              Remove
            </button>
            <button
              type="button"
              className="btn-quiet"
              disabled={busy}
              onClick={() => setConfirmDeleteId(null)}
            >
              Cancel
            </button>
          </div>
        </ConfirmPanel>
      )}
    </section>
  );
}
