import { useEffect, useMemo, useRef, useState, type FormEvent, type RefObject } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ACTIVITY_GROUP_OPTIONS,
  ACTIVITY_OTHER_OPTION,
  ACTIVITY_PAGE_SIZE,
  activityActionGroup,
  activityActors,
  filterActivityItems,
  groupActivityByDate,
  type ActivityGroupFilter,
} from '../activity';
import { api, errorMessage, type Activity, type Snapshot } from '../api';
import { ActivityFeed } from '../components/ActivityFeed';
import { NetWorthChart } from '../components/Chart';
import { FirstSnapshotState } from '../components/FirstSnapshotState';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import { scrollToTop } from '../focus';
import { IconAssets, IconCreditCard, IconPlus, IconWallet } from '../components/icons';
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
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import {
  currentMonthKolkata,
  formatCompact,
  formatInr,
  formatInrSummary,
  formatMonth,
  formatMonthShort,
  todayKolkata,
} from '../format';
import { sourceLabel } from '../labels';
import {
  buildLatestMemberShare,
  snapshotChartState,
  type OwnerHistorySeries,
} from '../snapshotState';
import {
  DEFAULT_SNAPSHOT_SORT,
  SNAPSHOT_SORT_OPTIONS,
  defaultSnapshotSortDirection,
  sortSnapshots,
  toggleSort,
  type SnapshotSortKey,
  type SnapshotSortState,
} from '../sorting';
import { MobileSortControl, SortHeader } from '../components/TableSort';
import { useApi } from '../useApi';
import './HistoryMemberShare.css';

type HistoryTab = 'snapshots' | 'activity';

function readHistoryTab(search: string, hash: string): HistoryTab {
  const params = new URLSearchParams(search);
  if (params.get('tab') === 'activity' || hash === '#activity') {
    return 'activity';
  }
  return 'snapshots';
}

interface HistoryData {
  snapshots: Snapshot[];
  activity: Activity[];
  ownerSeries: OwnerHistorySeries[];
}

export default function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const { data, loading, error, reload } = useApi<HistoryData>(async () => {
    const [snapshots, activity, owners] = await Promise.all([
      api.listHistory(),
      api.listActivity(50),
      api.listOwners(),
    ]);
    const ownerSeries = await Promise.all(
      owners.map(async (owner) => ({
        owner: owner.name,
        snapshots: await api.listHistory(owner.name),
      })),
    );
    return { snapshots, activity, ownerSeries };
  }, []);

  useEffect(() => {
    if (params.get('new') === '1') {
      setNotice(null);
      setShowForm(true);
    }
  }, [params]);

  function clearNewParam() {
    if (!params.has('new')) return;
    const next = new URLSearchParams(params);
    next.delete('new');
    setParams(next, { replace: true });
  }

  function openForm() {
    setNotice(null);
    setShowForm(true);
    scrollToTop();
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function handleCreated(month: string) {
    setShowForm(false);
    clearNewParam();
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
          <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
            <IconPlus size={16} /> Add snapshot
          </button>
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm && (
        <AddSnapshotForm
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      {loading && !data ? (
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
  const location = useLocation();
  const navigate = useNavigate();
  const activeTab = readHistoryTab(location.search, location.hash);
  const [sort, setSort] = useState<SnapshotSortState>(DEFAULT_SNAPSHOT_SORT);

  function handleSort(key: SnapshotSortKey) {
    setSort((current) => toggleSort(current, key, defaultSnapshotSortDirection));
  }

  function handleTabChange(next: HistoryTab) {
    const params = new URLSearchParams(location.search);
    if (next === 'activity') {
      params.set('tab', 'activity');
    } else {
      params.delete('tab');
    }
    const search = params.toString();
    navigate(
      {
        pathname: location.pathname,
        search: search ? `?${search}` : '',
        hash: '',
      },
      { replace: true },
    );
  }

  const ordered = [...data.snapshots].sort((a, b) => a.month.localeCompare(b.month));
  const newestFirst = [...ordered].reverse();
  const visibleSnapshots = sortSnapshots(newestFirst, sort, sourceLabel);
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
  const memberShare = useMemo(
    () => buildLatestMemberShare(data.ownerSeries),
    [data.ownerSeries],
  );
  const chartAriaLabel =
    trendState === 'trend'
      ? `Line chart of net worth from ${formatMonth(first.month)} to ${formatMonth(
          last.month,
        )}, ending at ${formatInr(last.net_worth_paise)}`
      : '';

  return (
    <>
      <Tabs
        label="History sections"
        value={activeTab}
        options={[
          { value: 'snapshots', label: 'Snapshots' },
          { value: 'activity', label: `Activity (${data.activity.length})` },
        ]}
        onChange={handleTabChange}
        className="history-tabs"
      />

      {activeTab === 'snapshots' ? (
        <>
          {last && netWorthDelta && (
            <div className="summary-cards summary-cards-3 history-stats">
              <StatCard
                label="Latest net worth"
                value={formatInrSummary(last.net_worth_paise)}
                hint={<span title={netWorthDelta.title}>{netWorthDelta.text}</span>}
                hintTone={netWorthDelta.tone}
                icon={<IconWallet size={20} />}
                tone="blue"
              />
              <StatCard
                label="Latest assets"
                value={formatInrSummary(last.assets_paise)}
                hint={formatMonth(last.month)}
                icon={<IconAssets size={20} />}
                tone="blue"
              />
              <StatCard
                label="Latest liabilities"
                value={formatInrSummary(last.liabilities_paise)}
                hint={formatMonth(last.month)}
                icon={<IconCreditCard size={20} />}
                tone="red"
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
              <EmptyState
                title="No snapshots yet"
                action={{ label: 'Add snapshot', onClick: onRecordSnapshot }}
              >
                Record this month&apos;s snapshot to start your history. Each snapshot keeps assets,
                liabilities and net worth for the month.
              </EmptyState>
            ) : trendState === 'single' ? (
              <FirstSnapshotState
                snapshot={last}
                action={
                  <button type="button" className="btn-outline btn-sm" onClick={onRecordSnapshot}>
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

          {ordered.length > 0 && (
            <section className="card history-card member-share-card" aria-labelledby="history-member-share-title">
              <div className="card-head">
                <div>
                  <h2 id="history-member-share-title">Net worth share by member</h2>
                  <p className="card-sub">
                    {memberShare ? formatMonth(memberShare.month) : 'Latest monthly snapshot'}
                  </p>
                </div>
              </div>
              {memberShare ? (
                <>
                  <div
                    className="member-share-bar"
                    role="img"
                    aria-label={memberShare.items
                      .map((item) => `${item.owner} ${item.sharePct.toFixed(1)}%`)
                      .join(', ')}
                  >
                    {memberShare.items
                      .filter((item) => item.barWidthPct > 0)
                      .map((item) => {
                        const toneIndex = memberShare.items.indexOf(item) % 5;
                        return (
                          <span
                            key={item.owner}
                            className={`member-share-segment member-share-tone-${toneIndex}`}
                            style={{ width: `${item.barWidthPct}%` }}
                          />
                        );
                      })}
                  </div>
                  <ul className="member-share-legend" aria-label="Net worth breakdown by member">
                    {memberShare.items.map((item, index) => (
                      <li className="member-share-row" key={item.owner}>
                        <span
                          className={`member-share-swatch member-share-tone-${index % 5}`}
                          aria-hidden="true"
                        />
                        <span className="member-share-name">{item.owner}</span>
                        <span className="member-share-amount fig">
                          {formatInrSummary(item.netWorthPaise)}
                        </span>
                        <span className="member-share-pct fig">{item.sharePct.toFixed(1)}%</span>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="member-share-empty">
                  Member share appears after the next monthly snapshot.
                </p>
              )}
            </section>
          )}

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
                        <SortHeader label="Month" column="month" sort={sort} onSort={handleSort} />
                        <SortHeader
                          label="Assets"
                          column="assets"
                          align="num"
                          sort={sort}
                          onSort={handleSort}
                        />
                        <SortHeader
                          label="Liabilities"
                          column="liabilities"
                          align="num"
                          sort={sort}
                          onSort={handleSort}
                        />
                        <SortHeader
                          label="Net worth"
                          column="net_worth"
                          align="num"
                          sort={sort}
                          onSort={handleSort}
                        />
                        <SortHeader
                          label="Source"
                          column="source"
                          sort={sort}
                          onSort={handleSort}
                        />
                      </tr>
                    </thead>
                    <tbody>
                      {visibleSnapshots.map((snapshot) => (
                        <tr key={snapshot.id}>
                          <td>
                            <div className="strong">{formatMonth(snapshot.month)}</div>
                            {snapshot.note && <div className="muted small">{snapshot.note}</div>}
                          </td>
                          <td className="num fig">{formatInrSummary(snapshot.assets_paise)}</td>
                          <td className="num fig">{formatInrSummary(snapshot.liabilities_paise)}</td>
                          <td className="num fig strong">{formatInrSummary(snapshot.net_worth_paise)}</td>
                          <td>
                            {sourceLabel(snapshot.source)}
                            {snapshot.locked && <span className="tag tag-gap">Locked</span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="history-mobile-sort-wrap">
                  <MobileSortControl
                    label="Sort snapshots"
                    options={SNAPSHOT_SORT_OPTIONS}
                    sort={sort}
                    defaultDirection={defaultSnapshotSortDirection}
                    onChange={setSort}
                  />
                </div>

                <div className="mobile-card-list history-mobile-list">
                  {visibleSnapshots.map((snapshot) => (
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
                            {formatInrSummary(snapshot.net_worth_paise)}
                          </div>
                          <div className="mobile-card-meta">Net worth</div>
                        </div>
                      </div>
                      <div className="mobile-card-foot history-mobile-figures">
                        <span>
                          <span className="muted">Assets</span>{' '}
                          <span className="fig strong">{formatInrSummary(snapshot.assets_paise)}</span>
                        </span>
                        <span>
                          <span className="muted">Liabilities</span>{' '}
                          <span className="fig strong">
                            {formatInrSummary(snapshot.liabilities_paise)}
                          </span>
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        </>
      ) : (
        <HistoryActivitySection items={data.activity} />
      )}
    </>
  );
}

function HistoryActivitySection({ items }: { items: Activity[] }) {
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState<ActivityGroupFilter>('all');
  const [actor, setActor] = useState('');
  const [visibleCount, setVisibleCount] = useState(ACTIVITY_PAGE_SIZE);

  const actors = useMemo(() => activityActors(items), [items]);
  const hasOtherGroup = useMemo(
    () => items.some((item) => activityActionGroup(item.action) === 'other'),
    [items],
  );
  const groupOptions = useMemo(
    () => (hasOtherGroup ? [...ACTIVITY_GROUP_OPTIONS, ACTIVITY_OTHER_OPTION] : ACTIVITY_GROUP_OPTIONS),
    [hasOtherGroup],
  );

  const filtered = useMemo(
    () => filterActivityItems(items, { query, group, actor }),
    [items, query, group, actor],
  );

  const visibleItems = useMemo(
    () => filtered.slice(0, visibleCount),
    [filtered, visibleCount],
  );

  const todayIso = todayKolkata();
  const dateGroups = useMemo(
    () => groupActivityByDate(visibleItems, todayIso),
    [visibleItems, todayIso],
  );

  const hasActiveFilters = query.trim() !== '' || group !== 'all' || actor !== '';
  const hasMore = visibleItems.length < filtered.length;

  function resetFilters() {
    setQuery('');
    setGroup('all');
    setActor('');
    setVisibleCount(ACTIVITY_PAGE_SIZE);
  }

  return (
    <section className="card history-card" aria-labelledby="history-activity-title">
      <div className="card-head">
        <div>
          <h2 id="history-activity-title">Activity</h2>
          <p className="card-sub">
            {items.length === 0
              ? 'Changes across your household'
              : `${items.length} recent ${items.length === 1 ? 'change' : 'changes'} across your household`}
          </p>
        </div>
      </div>

      {items.length === 0 ? (
        <EmptyState title="No activity yet">
          Changes to assets, loans, insurance and snapshots will appear here.
        </EmptyState>
      ) : (
        <>
          <div className="history-activity-filters">
            <input
              type="search"
              className="input history-activity-search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setVisibleCount(ACTIVITY_PAGE_SIZE);
              }}
              placeholder="Search activity…"
              aria-label="Search activity"
            />
            <select
              className="input history-activity-select"
              value={group}
              onChange={(event) => {
                setGroup(event.target.value as ActivityGroupFilter);
                setVisibleCount(ACTIVITY_PAGE_SIZE);
              }}
              aria-label="Filter activity by type"
            >
              {groupOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            {actors.length > 1 && (
              <select
                className="input history-activity-select"
                value={actor}
                onChange={(event) => {
                  setActor(event.target.value);
                  setVisibleCount(ACTIVITY_PAGE_SIZE);
                }}
                aria-label="Filter activity by actor"
              >
                <option value="">All actors</option>
                {actors.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            )}
            {hasActiveFilters && (
              <button
                type="button"
                className="btn-quiet btn-sm history-activity-reset"
                onClick={resetFilters}
              >
                Reset
              </button>
            )}
          </div>

          <p className="history-activity-status muted small" role="status" aria-live="polite">
            {filtered.length === 0
              ? 'No matching changes.'
              : `Showing ${visibleItems.length} of ${filtered.length} ${
                  filtered.length === 1 ? 'change' : 'changes'
                }`}
          </p>

          {filtered.length === 0 ? (
            <EmptyState
              title="No matching activity"
              secondaryAction={{ label: 'Clear filters', onClick: resetFilters }}
            >
              Try a different search or filter to see more changes.
            </EmptyState>
          ) : (
            <div className="history-activity-groups" role="feed" aria-label="Activity by date">
              {dateGroups.map((dateGroup) => (
                <section
                  key={dateGroup.dateKey}
                  className="history-activity-group"
                  aria-labelledby={`history-activity-date-${dateGroup.dateKey}`}
                >
                  <h3
                    id={`history-activity-date-${dateGroup.dateKey}`}
                    className="history-activity-date"
                  >
                    {dateGroup.label}
                  </h3>
                  <ActivityFeed items={dateGroup.items} />
                </section>
              ))}
            </div>
          )}

          {hasMore && (
            <div className="history-activity-more">
              <button
                type="button"
                className="btn-quiet"
                onClick={() => setVisibleCount((count) => count + ACTIVITY_PAGE_SIZE)}
              >
                Show more
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

type SnapshotErrors = { month: string };

const SNAPSHOT_ERROR_ORDER: readonly (keyof SnapshotErrors)[] = ['month'];
const SNAPSHOT_FIELD_IDS: Record<keyof SnapshotErrors, string> = {
  month: 'snapshot-month',
};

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
  const [errors, setErrors] = useState<FieldErrors<keyof SnapshotErrors>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
      const nextErrors: FieldErrors<keyof SnapshotErrors> = {
        month: 'Choose a month for the snapshot.',
      };
      setErrors(nextErrors);
      setError(null);
      window.requestAnimationFrame(() =>
        focusInvalidField(nextErrors, SNAPSHOT_ERROR_ORDER, SNAPSHOT_FIELD_IDS),
      );
      return;
    }
    setErrors({});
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
    <FormSheet
      open
      title="Add snapshot"
      intro="A snapshot copies the current assets, liabilities and net worth into the chosen month. Recording the same month again refreshes it unless it is locked."
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Record snapshot"
      busyLabel="Recording snapshot…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
      className="snapshot-form"
      returnFocusRef={returnFocusRef}
    >
      <section className="edit-form-section">
        <div className="form-grid">
          <Field label="Month" htmlFor="snapshot-month" error={errors.month}>
            <input
              id="snapshot-month"
              className="input"
              type="month"
              value={month}
              onChange={(event) => {
                setMonth(event.target.value);
                if (errors.month) setErrors({});
              }}
              {...invalidFieldProps('snapshot-month', errors.month)}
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
    </FormSheet>
  );
}
