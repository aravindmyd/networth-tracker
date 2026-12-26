import { Link } from 'react-router-dom';
import { api, type ReminderNotification } from '../api';
import { ReminderList } from '../components/Reminders';
import { EmptyState, ErrorBlock, Loading, PageHead } from '../components/ui';
import { useApi } from '../useApi';

export default function NotificationsPage() {
  const { data, loading, error, reload } = useApi<ReminderNotification[]>(
    () => api.listNotifications(100),
    [],
  );

  return (
    <div className="page notifications-page">
      <PageHead
        title="Notifications"
        sub="Reminder alerts for this household · checked daily at 08:00 IST"
      />
      {loading && !data && <Loading label="Loading reminders…" />}
      {error && <ErrorBlock message={error} onRetry={reload} />}
      {data && (
        <section className="card" aria-labelledby="reminder-alerts-title">
          <div className="card-head">
            <div>
              <h2 id="reminder-alerts-title">Reminder alerts</h2>
              <p className="card-sub">
                EMIs 3 days before · premiums and maturities at 30/7/1 days · monthly
                valuation checks
              </p>
            </div>
            <Link to="/" className="card-link">
              Coming up on Dashboard
            </Link>
          </div>
          {data.length === 0 ? (
            <EmptyState title="No reminders yet">
              When an EMI, insurance premium, maturity or valuation check is due, it will
              appear here once a day. Upcoming items are always visible in{' '}
              <Link to="/" className="lnk">
                Coming up
              </Link>{' '}
              on the Dashboard.
            </EmptyState>
          ) : (
            <ReminderList items={data} />
          )}
        </section>
      )}
    </div>
  );
}
