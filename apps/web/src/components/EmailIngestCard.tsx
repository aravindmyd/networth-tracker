import { useState } from 'react';
import { api, errorMessage, type IngestStatus } from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ErrorNote, Loading, Notice } from './ui';

function statusBadge(status: IngestStatus): { label: string; className: string } {
  if (!status.configured) {
    return { label: 'Not configured', className: 'badge' };
  }
  if (status.last_status === 'ok') {
    return { label: 'Healthy', className: 'badge badge-success' };
  }
  if (status.last_status === 'error') {
    return { label: 'Error', className: 'badge badge-danger' };
  }
  return { label: 'Never synced', className: 'badge' };
}

export function EmailIngestCard({ canSync }: { canSync: boolean }) {
  const { data, loading, error, reload } = useApi<IngestStatus>(
    () => api.ingestStatus(),
    [],
  );
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleSyncNow() {
    if (syncing || !canSync || !data?.configured) return;
    setSyncing(true);
    setSyncError(null);
    setNotice(null);
    try {
      const result = await api.triggerIngestPoll();
      setNotice(
        `Scanned ${result.scanned} email(s): ${result.imported} added, ${result.duplicates} duplicate(s), ${result.dropped} skipped.`,
      );
      reload();
    } catch (err) {
      setSyncError(errorMessage(err));
      reload();
    } finally {
      setSyncing(false);
    }
  }

  return (
    <section className="section" id="email-ingest" aria-labelledby="email-ingest-heading">
      <h3 className="serif" id="email-ingest-heading">
        Email ingest
      </h3>
      <p className="section-intro muted">
        Read-only IMAP polling for Indian bank and UPI alerts. Messages are never marked read or
        altered, and OTP or PIN emails are dropped in memory.
      </p>

      {loading && <Loading label="Loading email ingest status..." />}
      {!loading && error && <ErrorNote message={error} />}
      {!loading && data && (
        <div className="app-updates-card">
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '0.75rem',
              flexWrap: 'wrap',
            }}
          >
            <div>
              <strong>IMAP folder: {data.folder}</strong>
              {!data.enabled && data.configured && (
                <span className="muted" style={{ marginLeft: '0.5rem', fontSize: '0.9em' }}>
                  (schedule disabled)
                </span>
              )}
            </div>
            <span className={statusBadge(data).className}>{statusBadge(data).label}</span>
          </div>

          <dl className="kv settings-kv" style={{ marginTop: '0.75rem' }}>
            <div className="kv-row">
              <dt className="muted">Poll interval</dt>
              <dd className="fig">Every {data.poll_interval_minutes} min</dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Pending review</dt>
              <dd className="fig">{data.pending_count} item(s)</dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Last sync</dt>
              <dd className="fig">
                {data.last_poll_at ? formatDateTime(data.last_poll_at) : 'Never'}
              </dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Last imported</dt>
              <dd className="fig">{data.last_imported_count} transaction(s)</dd>
            </div>
          </dl>

          {data.last_status === 'error' && data.last_error && (
            <ErrorNote message={`Last sync failed: ${data.last_error}`} />
          )}

          {!data.configured && (
            <p className="hint" style={{ marginTop: '0.75rem' }}>
              Set <code>WT_IMAP_ENABLED=true</code>, <code>WT_IMAP_HOST</code>,{' '}
              <code>WT_IMAP_USERNAME</code>, and <code>WT_IMAP_PASSWORD</code> (use a read-only
              App Password for Gmail, Fastmail, or Outlook). You can also push SMS alerts to{' '}
              <code>POST /api/v1/ingest/message</code>.
            </p>
          )}

          {syncError && <ErrorNote message={syncError} />}
          {notice && <Notice>{notice}</Notice>}

          {canSync && data.configured && (
            <div className="form-actions" style={{ marginTop: '0.75rem' }}>
              <button
                type="button"
                className="btn"
                onClick={handleSyncNow}
                disabled={syncing}
                style={{ minHeight: '40px' }}
              >
                {syncing ? 'Syncing...' : 'Sync now'}
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
