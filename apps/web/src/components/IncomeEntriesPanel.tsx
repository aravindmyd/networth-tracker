import { useMemo, useState, type FormEvent } from 'react';
import {
  api,
  errorMessage,
  type Income,
  type IncomeCategory,
  type IncomeEntry,
  type Owner,
} from '../api';
import { formatMonthLabel } from '../expenses';
import { formatInr, paiseToRupeesInput, rupeesToPaise } from '../format';
import {
  INCOME_CATEGORY_OPTIONS,
  incomeCategoryLabel,
  summarizeIncomeCategories,
  unitemizedIncomeRows,
} from '../income';
import { IconEdit, IconTrash } from './icons';
import { ErrorNote, Field, Notice } from './ui';

interface IncomeEntriesListProps {
  monthEntries: IncomeEntry[];
  legacyRows: Income[];
  totalPaise: number;
  split: ReturnType<typeof summarizeIncomeCategories>;
  editingId: number | null;
  busy: boolean;
  onEdit: (entry: IncomeEntry) => void;
  onDelete: (entry: IncomeEntry) => void;
  onClearLegacy: (row: Income) => void;
}

export function IncomeEntriesList({
  monthEntries,
  legacyRows,
  totalPaise,
  split,
  editingId,
  busy,
  onEdit,
  onDelete,
  onClearLegacy,
}: IncomeEntriesListProps) {
  return (
    <>
      <div className="exp-income-summary">
        <div className="exp-income-total-row">
          <span className="muted">Month total</span>
          <strong className="fig exp-income-total">{formatInr(totalPaise)}</strong>
        </div>
        {split.length > 0 && (
          <div className="exp-income-pills" aria-label="Income category split">
            {split.map((part) => (
              <span className="exp-income-pill" key={part.category}>
                <span>{part.label}</span>
                <strong className="fig">{formatInr(part.amountPaise)}</strong>
              </span>
            ))}
          </div>
        )}
      </div>

      {monthEntries.length > 0 && (
        <div className="exp-income-list" aria-label="Income entries">
          {monthEntries.map((entry) => (
            <div
              className={`exp-income-row${editingId === entry.id ? ' is-editing' : ''}`}
              key={entry.id}
            >
              <div className="exp-income-row-main">
                <div className="exp-income-row-title">
                  <strong>{entry.label}</strong>
                </div>
                <div className="exp-income-row-meta muted">
                  <span className="exp-income-cat-pill">
                    {incomeCategoryLabel(entry.category)}
                  </span>
                  {entry.owner && <span>{entry.owner}</span>}
                  {entry.received_on && <span>{entry.received_on}</span>}
                  {entry.note && <span>{entry.note}</span>}
                </div>
              </div>
              <div className="exp-income-row-end">
                <strong className="fig exp-income-row-amount">
                  {formatInr(entry.amount_paise)}
                </strong>
                <div className="exp-income-row-actions">
                  <button
                    type="button"
                    className="btn-quiet exp-icon-btn"
                    aria-label={`Edit ${entry.label}`}
                    disabled={busy}
                    onClick={() => onEdit(entry)}
                  >
                    <IconEdit />
                  </button>
                  <button
                    type="button"
                    className="btn-quiet exp-icon-btn is-danger"
                    aria-label={`Delete ${entry.label}`}
                    disabled={busy}
                    onClick={() => onDelete(entry)}
                  >
                    <IconTrash />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {legacyRows.length > 0 && (
        <div className="exp-income-list" aria-label="Unitemized income">
          {legacyRows.map((row) => (
            <div className="exp-income-row" key={`${row.month}-${row.owner ?? 'shared'}`}>
              <div className="exp-income-row-main">
                <div className="exp-income-row-title">
                  <strong>{row.owner || 'Unassigned'}</strong>
                </div>
                <div className="exp-income-row-meta muted">
                  <span className="exp-income-cat-pill">Unitemized</span>
                </div>
              </div>
              <div className="exp-income-row-end">
                <strong className="fig exp-income-row-amount">
                  {formatInr(row.take_home_paise)}
                </strong>
                <div className="exp-income-row-actions">
                  <button
                    type="button"
                    className="btn-quiet exp-icon-btn is-danger"
                    aria-label={`Clear income for ${row.owner || 'Unassigned'}`}
                    disabled={busy}
                    onClick={() => onClearLegacy(row)}
                  >
                    <IconTrash />
                  </button>
                </div>
              </div>
            </div>
          ))}
          <p className="muted exp-income-legacy-hint">
            Add a source (e.g. Freelance, Bonus) to split this total.
          </p>
        </div>
      )}
    </>
  );
}

interface IncomeEntriesPanelProps {
  month: string;
  onMonthChange: (month: string) => void;
  owners: Owner[];
  incomes: Income[];
  entries: IncomeEntry[];
  onChanged: () => void;
}

export function IncomeEntriesPanel({
  month,
  onMonthChange,
  owners,
  incomes,
  entries,
  onChanged,
}: IncomeEntriesPanelProps) {
  const [editId, setEditId] = useState<number | null>(null);
  const [label, setLabel] = useState('');
  const [category, setCategory] = useState<IncomeCategory>('salary');
  const [amount, setAmount] = useState('');
  const [owner, setOwner] = useState('');
  const [receivedOn, setReceivedOn] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const monthRows = useMemo(
    () => incomes.filter((row) => row.month === month),
    [incomes, month],
  );
  const monthEntries = useMemo(
    () => entries.filter((entry) => entry.month === month),
    [entries, month],
  );
  const legacyRows = useMemo(
    () => unitemizedIncomeRows(monthRows, monthEntries),
    [monthRows, monthEntries],
  );
  const split = useMemo(
    () => summarizeIncomeCategories(monthEntries),
    [monthEntries],
  );
  const totalPaise = useMemo(
    () =>
      monthEntries.reduce((sum, entry) => sum + entry.amount_paise, 0) +
      legacyRows.reduce((sum, row) => sum + row.take_home_paise, 0),
    [monthEntries, legacyRows],
  );

  function resetForm(keepNotice = false) {
    setEditId(null);
    setLabel('');
    setCategory('salary');
    setAmount('');
    setOwner('');
    setReceivedOn('');
    setNote('');
    setError(null);
    if (!keepNotice) setNotice(null);
  }

  function handleMonthChange(nextMonth: string) {
    if (!nextMonth) return;
    resetForm();
    onMonthChange(nextMonth);
  }

  function startEdit(entry: IncomeEntry) {
    setError(null);
    setNotice(null);
    setEditId(entry.id);
    setLabel(entry.label);
    setCategory(entry.category);
    setAmount(paiseToRupeesInput(entry.amount_paise));
    setOwner(entry.owner || '');
    setReceivedOn(entry.received_on || '');
    setNote(entry.note || '');
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const cleanedLabel = label.trim();
    if (!cleanedLabel) {
      setError('Enter a label for this income entry.');
      return;
    }
    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter an amount greater than zero.');
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const payload = {
        month,
        owner: owner || null,
        label: cleanedLabel,
        category,
        amount_paise: amountPaise,
        received_on: receivedOn || null,
        note: note.trim() || null,
      };
      if (editId !== null) {
        await api.updateIncomeEntry(editId, payload);
        setNotice(`Income entry updated for ${formatMonthLabel(month)}.`);
      } else {
        await api.createIncomeEntry(payload);
        setNotice(`Income entry added for ${formatMonthLabel(month)}.`);
      }
      resetForm(true);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(entry: IncomeEntry) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteIncomeEntry(entry.id);
      if (editId === entry.id) {
        resetForm(true);
      }
      setNotice(`Deleted "${entry.label}".`);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleClearLegacy(row: Income) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.putIncome(row.month, 0, row.owner ?? null);
      setNotice('Income cleared for this member and month.');
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="exp-income-settings-panel" aria-labelledby="settings-income-entries-heading">
      <div className="exp-income-settings-head">
        <div>
          <h3 id="settings-income-entries-heading" className="exp-income-settings-title">
            Itemized income entries
          </h3>
          <p className="muted exp-income-settings-intro">
            Add individual sources such as Salary, Freelance, or Bonus to break down monthly income.
          </p>
        </div>
        <div className="exp-income-month-field">
          <Field label="Month" htmlFor="settings-inc-month">
            <input
              id="settings-inc-month"
              className="input"
              type="month"
              value={month}
              onChange={(event) => handleMonthChange(event.target.value)}
            />
          </Field>
        </div>
      </div>

      {error && <ErrorNote message={error} />}
      {notice && !error && <Notice>{notice}</Notice>}

      <IncomeEntriesList
        monthEntries={monthEntries}
        legacyRows={legacyRows}
        totalPaise={totalPaise}
        split={split}
        editingId={editId}
        busy={busy}
        onEdit={startEdit}
        onDelete={(entry) => void handleDelete(entry)}
        onClearLegacy={(row) => void handleClearLegacy(row)}
      />

      <form className="form settings-form" onSubmit={handleSubmit} noValidate>
        <div className="exp-income-form-head">
          <strong>{editId !== null ? 'Edit income entry' : 'Add income entry'}</strong>
          {editId !== null && (
            <button
              type="button"
              className="btn-link"
              disabled={busy}
              onClick={() => resetForm()}
            >
              Cancel edit
            </button>
          )}
        </div>

        <div className="form-grid">
          <Field label="Label" htmlFor="settings-inc-label">
            <input
              id="settings-inc-label"
              className="input"
              placeholder="e.g. Salary, Freelance - Acme"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              required
            />
          </Field>
          <Field label="Category" htmlFor="settings-inc-category">
            <select
              id="settings-inc-category"
              className="input"
              value={category}
              onChange={(event) => setCategory(event.target.value as IncomeCategory)}
            >
              {INCOME_CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Amount (₹)" htmlFor="settings-inc-amount">
            <input
              id="settings-inc-amount"
              className="input fig"
              inputMode="decimal"
              placeholder="0.00"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              required
            />
          </Field>
          <Field label="Family member" htmlFor="settings-inc-owner">
            <select
              id="settings-inc-owner"
              className="input"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Unassigned / Household</option>
              {owners.map((member) => (
                <option key={member.id} value={member.name}>
                  {member.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Received on (optional)" htmlFor="settings-inc-received-on">
            <input
              id="settings-inc-received-on"
              className="input"
              type="date"
              value={receivedOn}
              onChange={(event) => setReceivedOn(event.target.value)}
            />
          </Field>
          <Field label="Note (optional)" htmlFor="settings-inc-note">
            <input
              id="settings-inc-note"
              className="input"
              placeholder="Optional note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </Field>
        </div>

        <div className="form-actions">
          <button type="submit" className="btn-outline" disabled={busy}>
            {busy
              ? 'Saving…'
              : editId !== null
                ? 'Save changes'
                : 'Add income entry'}
          </button>
        </div>
      </form>
    </div>
  );
}
