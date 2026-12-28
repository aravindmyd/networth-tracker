import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, errorMessage, type ReminderNotification, type UpcomingItem } from '../api';
import { ReminderList } from '../components/Reminders';
import { EmptyState, ErrorBlock, Loading, PageHead } from '../components/ui';
import { UpcomingGroups } from '../components/UpcomingList';
import { countUpcomingAttention, filterDismissedUpcoming, UPCOMING_DAYS } from '../upcoming';
import { useApi } from '../useApi';

export default function NotificationsPage() {
  const upcoming = useApi<UpcomingItem[]>(
    () => api.listUpcoming(UPCOMING_DAYS),
    [],
  );
  const reminders = useApi<ReminderNotification[]>(
    () => api.listNotifications(100, true),
    [],
  );
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const allReminders = reminders.data ?? [];
  const activeReminders = allReminders.filter((item) => !item.dismissed);
  const dismissedReminders = allReminders.filter((item) => item.dismissed);
  const dismissedKeys = new Set(dismissedReminders.map((item) => item.item_key));

  const visibleUpcoming = upcoming.data
    ? filterDismissedUpcoming(upcoming.data, dismissedKeys)
    : null;
  const dueCounts = visibleUpcoming ? countUpcomingAttention(visibleUpcoming) : null;
  const dueSubtitle = dueCounts
    ? [
        'Live calculated items · Whole household',
        dueCounts.total > 0
          ? `${dueCounts.total} ${dueCounts.total === 1 ? 'item' : 'items'}`
          : null,
        dueCounts.overdue > 0 ? `${dueCounts.overdue} overdue` : null,
      ]
        .filter(Boolean)
        .join(' · ')
    : 'Live calculated items · Whole household';

  async function handleDismiss(item: ReminderNotification) {
    if (busyKey) return;
    setBusyKey(item.item_key);
    setActionError(null);
    try {
      await api.dismissNotification(item.item_key);
      await reminders.reload();
      window.dispatchEvent(new Event('wt:notifications-changed'));
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  async function handleRestore(item: ReminderNotification) {
    if (busyKey) return;
    setBusyKey(item.item_key);
    setActionError(null);
    try {
      await api.restoreNotification(item.item_key);
      await reminders.reload();
      window.dispatchEvent(new Event('wt:notifications-changed'));
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="page notifications-page">
      <PageHead
        title="Notifications"
        sub={`Due items (next ${UPCOMING_DAYS} days & overdue) and saved daily reminder log`}
      />

      {actionError && (
        <div className="form-error" role="alert">
          {actionError}
        </div>
      )}

      <section className="card" aria-labelledby="due-upcoming-title">
        <div className="card-head">
          <div>
            <h2 id="due-upcoming-title">Due now &amp; upcoming ({UPCOMING_DAYS} days)</h2>
            <p className="card-sub">{dueSubtitle}</p>
          </div>
          <Link to="/" className="card-link">
            Coming up on Dashboard
          </Link>
        </div>
        {upcoming.loading && !upcoming.data && <Loading label="Loading due items…" />}
        {upcoming.error && <ErrorBlock message={upcoming.error} onRetry={upcoming.reload} />}
        {visibleUpcoming && dueCounts && dueCounts.total === 0 && (
          <EmptyState title="Nothing due soon">
            No unpaid credit card bills, EMIs, insurance premiums or loan maturities are due in
            the next {UPCOMING_DAYS} days or overdue.
          </EmptyState>
        )}
        {visibleUpcoming && dueCounts && dueCounts.total > 0 && (
          <UpcomingGroups items={visibleUpcoming} />
        )}
      </section>

      <section className="card" aria-labelledby="reminder-log-title">
        <div className="card-head">
          <div>
            <h2 id="reminder-log-title">Saved reminder log</h2>
            <p className="card-sub">
              Checked daily at 08:00 IST · EMIs 3 days before · premiums and maturities at
              30/7/1 days · monthly valuation checks
            </p>
          </div>
        </div>
        {reminders.loading && !reminders.data && <Loading label="Loading saved reminders…" />}
        {reminders.error && <ErrorBlock message={reminders.error} onRetry={reminders.reload} />}
        {reminders.data && activeReminders.length === 0 && (
          <EmptyState
            title={
              dismissedReminders.length > 0
                ? 'All reminders dismissed'
                : 'No daily reminder emails logged yet'
            }
          >
            {dismissedReminders.length > 0
              ? 'Active reminders you dismiss appear in the Dismissed section below.'
              : 'Daily reminder notifications are recorded here once a day at 08:00 IST. Any live overdue or upcoming items are shown above.'}
          </EmptyState>
        )}
        {reminders.data && activeReminders.length > 0 && (
          <ReminderList
            items={activeReminders}
            onDismiss={(item) => void handleDismiss(item)}
            busyKey={busyKey}
          />
        )}
      </section>

      {reminders.data && dismissedReminders.length > 0 && (
        <section className="card" aria-labelledby="dismissed-reminders-title">
          <div className="card-head">
            <div>
              <h2 id="dismissed-reminders-title">Dismissed</h2>
              <p className="card-sub">
                Hidden from your bell badge and active list. Restore any item to bring it back.
              </p>
            </div>
          </div>
          <ReminderList
            items={dismissedReminders}
            onRestore={(item) => void handleRestore(item)}
            busyKey={busyKey}
          />
        </section>
      )}
    </div>
  );
}
