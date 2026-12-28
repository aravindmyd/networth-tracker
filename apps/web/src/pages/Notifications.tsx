import { Link } from 'react-router-dom';
import { api, type ReminderNotification, type UpcomingItem } from '../api';
import { ReminderList } from '../components/Reminders';
import { EmptyState, ErrorBlock, Loading, PageHead } from '../components/ui';
import { UpcomingGroups } from '../components/UpcomingList';
import { countUpcomingAttention, UPCOMING_DAYS } from '../upcoming';
import { useApi } from '../useApi';

export default function NotificationsPage() {
  const upcoming = useApi<UpcomingItem[]>(
    () => api.listUpcoming(UPCOMING_DAYS),
    [],
  );
  const reminders = useApi<ReminderNotification[]>(
    () => api.listNotifications(100),
    [],
  );

  const dueCounts = upcoming.data ? countUpcomingAttention(upcoming.data) : null;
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

  return (
    <div className="page notifications-page">
      <PageHead
        title="Notifications"
        sub={`Due items (next ${UPCOMING_DAYS} days & overdue) and saved daily reminder log`}
      />

      <section className="card" aria-labelledby="due-upcoming-title">
        <div className="card-head">
          <div>
            <h2 id="due-upcoming-title">Due now &amp; upcoming ({UPCOMING_DAYS} days)</h2>
            <p className="card-sub">{dueSubtitle}</p>
          </div>
          <Link to="/" className="card-link">
            Needs attention on Dashboard
          </Link>
        </div>
        {upcoming.loading && !upcoming.data && <Loading label="Loading due items…" />}
        {upcoming.error && <ErrorBlock message={upcoming.error} onRetry={upcoming.reload} />}
        {upcoming.data && dueCounts && dueCounts.total === 0 && (
          <EmptyState title="Nothing due soon">
            No unpaid EMIs, insurance premiums or loan maturities are due in the next{' '}
            {UPCOMING_DAYS} days or overdue.
          </EmptyState>
        )}
        {upcoming.data && dueCounts && dueCounts.total > 0 && (
          <UpcomingGroups items={upcoming.data} />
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
        {reminders.data && reminders.data.length === 0 && (
          <EmptyState title="No daily reminder emails logged yet">
            Daily reminder notifications are recorded here once a day at 08:00 IST. Any
            live overdue or upcoming items are shown above.
          </EmptyState>
        )}
        {reminders.data && reminders.data.length > 0 && (
          <ReminderList items={reminders.data} />
        )}
      </section>
    </div>
  );
}
