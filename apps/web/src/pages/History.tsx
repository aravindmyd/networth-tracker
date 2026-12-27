import { useRef, useState, type FormEvent, type RefObject } from 'react';
import { api, errorMessage, type Activity, type Snapshot } from '../api';
import { ActivityFeed } from '../components/ActivityFeed';
import { NetWorthChart } from '../components/Chart';
import { FirstSnapshotState } from '../components/FirstSnapshotState';
import { FormPanel } from '../components/FormPanel';
import { IconAssets, IconCreditCard, IconPlus, IconWallet } from '../components/icons';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  StatCard,
} from '../components/ui';
import {
  currentMonthKolkata,
  formatCompact,
  formatInr,
  formatMonth,
  formatMonthShort,
} from '../format';
import { sourceLabel } from '../labels';
import { snapshotChartState } from '../snapshotState';
import { useApi } from '../useApi';

interface HistoryData {
  snapshots: Snapshot[];
  activity: Activity[];
}

export default function HistoryPage() {
  const [showForm, setShowForm] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const { data, loading, error, reload } = useApi<HistoryData>(async () => {
    const [snapshots, activity] = await Promise.all([api.listHistory(), api.listActivity(50)]);
    return { snapshots, activity };
  }, []);

  function openForm() {
    setNotice(null);
    setShowForm(true);
    window.scrollTo(0, 0);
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
    <div className="page history-page">
      <PageHead
        title="History"
        sub={
          data
            ? `${data.snapshots.length} monthly ${data.snapshots.length === 1 ? 'snapshot' : 'snapshots'} · Auto-saved at month end (23:55 IST)`
            : undefined
        }
        actions={
          !showForm ? (
            <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
              <IconPlus size={16} /> Add snapshot
            </button>
          ) : undefined
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm ? (
        <AddSnapshotForm
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      ) : loading && !data ? (
        <Loading label="Loading history…" />
      ) : error && !data ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : data ? (
        <HistoryContent data={data} onRecordSnapshot={openForm} />
      ) : null}
    </div>
  );
}

function snapshotDeltaHint(current: Snapshot, previous: Snapshot | undefined): {
  text: string;
  tone: 'positive' | 'negative' | 'muted';
  title?: string;
} {
  if (!previous) {
    return { text: formatMonth(current.month), tone: 'muted' };
  }
  const diff = current.net_worth_paise - previous.net_worth_paise;
  const prevLabel = formatMonthShort(previous.month);
  if (diff === 0) {
    return { text: `No change vs ${prevLabel}`, tone: 'muted' };
  }
  const pct = previous.net_worth_paise !== 0 ? (diff / previous.net_worth_paise) * 100 : null;
  const sign = diff > 0 ? '+' : '−';
  const magnitude =
    pct !== null ? `${sign}${Math.abs(pct).toFixed(1)}%` : `${sign}${formatCompact(Math.abs(diff))}`;
  return {
    text: `${diff > 0 ? '↑' : '↓'} ${magnitude} vs ${prevLabel}`,
    tone: diff > 0 ? 'positive' : 'negative',
    title: `${formatInr(Math.abs(diff))} ${diff > 0 ? 'higher' : 'lower'} than ${formatMonth(previous.month)}`,
  };
}

function HistoryContent({
  data,
  onRecordSnapshot,
}: {
  data: HistoryData;
  onRecordSnapshot: () => void;
}) {
  const ordered = [...data.snapshots].sort((a, b) => a.month.localeCompare(b.month));
  const newestFirst = [...ordered].reverse();
  const trendState = snapshotChartState(ordered.length);
  const chartPoints = ordered.map((snapshot) => ({
    label: formatMonthShort(snapshot.month),
    fullLabel: formatMonth(snapshot.month),
    value: snapshot.net_worth_paise,
  }));
  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  const previous = ordered.length >= 2 ? ordered[ordered.length - 2] : undefined;
  const netWorthDelta = last ? snapshotDeltaHint(last, previous) : null;
  const chartAriaLabel =
    trendState === 'trend'
      ? `Line chart of net worth from ${formatMonth(first.month)} to ${formatMonth(
          last.month,
        )}, ending at ${formatInr(last.net_worth_paise)}`
      : '';

  return (
    <>
      {last && netWorthDelta && (
        <div className="summary-cards summary-cards-3 history-stats">
          <StatCard
            label="Latest net worth"
            value={formatInr(last.net_worth_paise)}
            hint={<span title={netWorthDelta.title}>{netWorthDelta.text}</span>}
            hintTone={netWorthDelta.tone}
            icon={<IconWallet size={20} />}
            tone="blue"
          />
          <StatCard
            label="Latest assets"
            value={formatInr(last.assets_paise)}
            hint={formatMonth(last.month)}
            icon={<IconAssets size={20} />}
            tone="blue"
          />
          <StatCard
            label="Latest liabilities"
            value={formatInr(last.liabilities_paise)}
            hint={formatMonth(last.month)}
            icon={<IconCreditCard size={20} />}
            tone={last.liabilities_paise > 0 ? 'red' : 'neutral'}
          />
        </div>
      )}

      <section className="card history-card" aria-labelledby="history-trend-title">
        <div className="card-head">
          <div>
            <h2 id="history-trend-title">Net worth over time</h2>
            <p className="card-sub">
              {trendState === 'empty'
                ? 'No snapshots recorded yet'
                : trendState === 'single'
                  ? 'First snapshot recorded'
                  : `${ordered.length} monthly snapshots`}
            </p>
          </div>
        </div>
        {trendState === 'empty' ? (
          <EmptyState title="No snapshots yet">
            Record this month&apos;s snapshot to start your history. Each snapshot keeps assets,
            liabilities and net worth for the month.
          </EmptyState>
        ) : trendState === 'single' ? (
          <FirstSnapshotState
            snapshot={last}
            action={
              <button type="button" className="btn btn-sm" onClick={onRecordSnapshot}>
                Record snapshot
              </button>
            }
          />
        ) : (
          <div className="chart-wrap">
            <NetWorthChart points={chartPoints} ariaLabel={chartAriaLabel} />
          </div>
        )}
      </section>

      <section className="card history-card" aria-labelledby="history-snapshots-title">
        <div className="card-head">
          <div>
            <h2 id="history-snapshots-title">Monthly snapshots</h2>
            <p className="card-sub">
              {newestFirst.length === 0
                ? 'Saved balance sheets by month'
                : `${newestFirst.length} ${newestFirst.length === 1 ? 'month' : 'months'} recorded · Newest first`}
            </p>
          </div>
        </div>
        {newestFirst.length === 0 ? (
          <EmptyState title="No monthly snapshots yet">
            Use Add snapshot to record the current balance sheet for a month.
          </EmptyState>
        ) : (
          <>
            <div
              className="table-scroll in-card desktop-only"
              role="region"
              aria-label="Monthly snapshots"
              tabIndex={0}
            >
              <table className="data-table history-snap-table">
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
                      <td className="num fig">{formatInr(snapshot.assets_paise)}</td>
                      <td className="num fig">{formatInr(snapshot.liabilities_paise)}</td>
                      <td className="num fig strong">{formatInr(snapshot.net_worth_paise)}</td>
                      <td>
                        {sourceLabel(snapshot.source)}
                        {snapshot.locked && <span className="tag tag-gap">Locked</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mobile-card-list history-mobile-list">
              {newestFirst.map((snapshot) => (
                <div className="mobile-card history-mobile-card" key={snapshot.id}>
                  <div className="mobile-card-row">
                    <div className="mobile-card-main">
                      <div className="mobile-card-title">{formatMonth(snapshot.month)}</div>
                      {snapshot.note && <div className="mobile-card-meta">{snapshot.note}</div>}
                      <div className="mobile-card-meta">
                        {sourceLabel(snapshot.source)}
                        {snapshot.locked && <span className="tag tag-gap">Locked</span>}
                      </div>
                    </div>
                    <div className="mobile-card-side">
                      <div className="mobile-card-value fig">
                        {formatInr(snapshot.net_worth_paise)}
                      </div>
                      <div className="mobile-card-meta">Net worth</div>
                    </div>
                  </div>
                  <div className="mobile-card-foot history-mobile-figures">
                    <span>
                      <span className="muted">Assets</span>{' '}
                      <span className="fig strong">{formatInr(snapshot.assets_paise)}</span>
                    </span>
                    <span>
                      <span className="muted">Liabilities</span>{' '}
                      <span className="fig strong">{formatInr(snapshot.liabilities_paise)}</span>
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </section>

      <section className="card history-card" aria-labelledby="history-activity-title">
        <div className="card-head">
          <div>
            <h2 id="history-activity-title">Activity</h2>
            <p className="card-sub">
              {data.activity.length === 0
                ? 'Changes across your household'
                : `Latest ${data.activity.length} ${data.activity.length === 1 ? 'change' : 'changes'} across your household`}
            </p>
          </div>
        </div>
        <ActivityFeed items={data.activity} />
      </section>
    </>
  );
}

function AddSnapshotForm({
  returnFocusRef,
  onCreated,
  onCancel,
}: {
  returnFocusRef?: RefObject<HTMLElement | null>;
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
    <FormPanel
      title="Add snapshot"
      headingId="add-snapshot-title"
      intro="A snapshot copies the current assets, liabilities and net worth into the chosen month. Recording the same month again refreshes it unless it is locked."
      onCancel={onCancel}
      busy={busy}
      returnFocusRef={returnFocusRef}
      showHeaderCancel={false}
    >
      <form className="form edit-form snapshot-form" onSubmit={handleSubmit} noValidate>
        <section className="edit-form-section">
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
        </section>
        {error && <ErrorNote message={error} />}
        <div className="form-actions edit-form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Recording snapshot…' : 'Record snapshot'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </FormPanel>
  );
}
