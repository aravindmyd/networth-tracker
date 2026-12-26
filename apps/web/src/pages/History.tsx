import { useState, type FormEvent } from 'react';
import { api, errorMessage, type Activity, type Snapshot } from '../api';
import { ActivityFeed } from '../components/ActivityFeed';
import { NetWorthChart } from '../components/Chart';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import {
  currentMonthKolkata,
  formatInr,
  formatMonth,
  formatMonthShort,
} from '../format';
import { sourceLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

interface HistoryData {
  snapshots: Snapshot[];
  activity: Activity[];
}

export default function HistoryPage() {
  const { owner, view } = useOwnerFilter();
  const [showForm, setShowForm] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const { data, loading, error, reload } = useApi<HistoryData>(async () => {
    const [snapshots, activity] = await Promise.all([api.listHistory(), api.listActivity(50)]);
    return { snapshots, activity };
  }, []);

  function openForm() {
    setNotice(null);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
  }

  function handleCreated(month: string) {
    setShowForm(false);
    setNotice(`Snapshot recorded for ${formatMonth(month)}.`);
    reload();
  }

  return (
    <div className="page">
      <PageHead
        title="History"
        sub={
          data
            ? `${data.snapshots.length} monthly ${data.snapshots.length === 1 ? 'snapshot' : 'snapshots'} · Auto-saved at month end (23:55 IST)`
            : undefined
        }
        actions={
          showForm ? (
            <button type="button" className="btn-quiet" onClick={closeForm}>
              Close form
            </button>
          ) : (
            <button type="button" className="btn" onClick={openForm}>
              Add snapshot
            </button>
          )
        }
      />

      {(owner || view) && (
        <p className="state-note">
          Monthly snapshots and activity are household-level. The member or custom view filter
          applies to Dashboard, Assets, Loans and Insurance.
        </p>
      )}

      {notice && <Notice>{notice}</Notice>}

      {showForm && <AddSnapshotForm onCreated={handleCreated} onCancel={closeForm} />}

      {loading && !data ? (
        <div className="section section-flush">
          <Loading label="Loading history…" />
        </div>
      ) : error && !data ? (
        <div className="section section-flush">
          <ErrorBlock message={error} onRetry={reload} />
        </div>
      ) : data ? (
        <HistoryContent data={data} />
      ) : null}
    </div>
  );
}

function HistoryContent({ data }: { data: HistoryData }) {
  const ordered = [...data.snapshots].sort((a, b) => a.month.localeCompare(b.month));
  const newestFirst = [...ordered].reverse();
  const chartPoints = ordered.map((snapshot) => ({
    label: formatMonthShort(snapshot.month),
    fullLabel: formatMonth(snapshot.month),
    value: snapshot.net_worth_paise,
  }));
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  const chartAriaLabel =
    ordered.length === 0
      ? ''
      : ordered.length === 1
        ? `Net worth of ${formatInr(last.net_worth_paise)} recorded for ${formatMonth(last.month)}`
        : `Line chart of net worth from ${formatMonth(first.month)} to ${formatMonth(
            last.month,
          )}, ending at ${formatInr(last.net_worth_paise)}`;

  return (
    <>
      <section className="section section-flush">
        <h2 className="serif">Net worth over time</h2>
        {ordered.length === 0 ? (
          <EmptyState title="No snapshots yet">
            Record this month's snapshot to start your history. Each snapshot keeps assets,
            liabilities and net worth for the month.
          </EmptyState>
        ) : (
          <div className="chart-wrap">
            <NetWorthChart points={chartPoints} ariaLabel={chartAriaLabel} />
            {ordered.length === 1 && (
              <p className="muted small chart-note">
                One snapshot so far. Record another month to see a trend.
              </p>
            )}
          </div>
        )}
      </section>

      <section className="section">
        <h2 className="serif">Monthly snapshots</h2>
        {newestFirst.length === 0 ? (
          <EmptyState title="No monthly snapshots yet">
            Use Add snapshot to record the current balance sheet for a month.
          </EmptyState>
        ) : (
          <div className="table-scroll" role="region" aria-label="Monthly snapshots" tabIndex={0}>
            <table className="ledger-table snap-table">
              <thead>
                <tr>
                  <th scope="col">Month</th>
                  <th scope="col" className="num">Assets</th>
                  <th scope="col" className="num">Liabilities</th>
                  <th scope="col" className="num">Net worth</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {newestFirst.map((snapshot) => (
                  <tr key={snapshot.id}>
                    <td>
                      <div className="strong">{formatMonth(snapshot.month)}</div>
                      {snapshot.note && <div className="muted small">{snapshot.note}</div>}
                    </td>
                    <td className="num">{formatInr(snapshot.assets_paise)}</td>
                    <td className="num">{formatInr(snapshot.liabilities_paise)}</td>
                    <td className="num strong">{formatInr(snapshot.net_worth_paise)}</td>
                    <td>
                      {sourceLabel(snapshot.source)}
                      {snapshot.locked && <span className="tag tag-gap">Locked</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="section">
        <h2 className="serif">Activity</h2>
        <div className="activity-wrap">
          <ActivityFeed items={data.activity} />
        </div>
      </section>
    </>
  );
}

function AddSnapshotForm({
  onCreated,
  onCancel,
}: {
  onCreated: (month: string) => void;
  onCancel: () => void;
}) {
  const [month, setMonth] = useState(currentMonthKolkata());
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
      setError('Choose a month for the snapshot.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.createSnapshot({ month, ...(note.trim() ? { note: note.trim() } : {}) });
      onCreated(month);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Add snapshot</h2>
      <p className="panel-intro">
        A snapshot copies the current assets, liabilities and net worth into the chosen month.
        Recording the same month again refreshes it unless it is locked.
      </p>
      <form className="form snapshot-form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field label="Month" htmlFor="snapshot-month">
            <input
              id="snapshot-month"
              className="input"
              type="month"
              value={month}
              onChange={(event) => setMonth(event.target.value)}
            />
          </Field>
          <Field label="Note" htmlFor="snapshot-note" hint="Optional.">
            <input
              id="snapshot-note"
              className="input"
              type="text"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="e.g. Year-end review"
              autoComplete="off"
            />
          </Field>
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Recording snapshot…' : 'Record snapshot'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
