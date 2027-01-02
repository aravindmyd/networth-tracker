import { useState } from 'react';
import { api, errorMessage, type RemoteBackupStatus } from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ErrorNote, Loading, Notice } from './ui';

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return 'Unknown';
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  const mb = kb / 1024;
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

function statusBadge(status: RemoteBackupStatus): { label: string; className: string } {
  if (!status.configured) {
    return { label: 'Not configured', className: 'badge' };
  }
  if (status.last_status === 'ok') {
    return { label: 'Healthy', className: 'badge badge-success' };
  }
  if (status.last_status === 'error') {
    return { label: 'Error', className: 'badge badge-danger' };
  }
  return { label: 'Never run', className: 'badge' };
}

export function ScheduledCloudBackupCard({ canRun }: { canRun: boolean }) {
  const { data, loading, error, reload } = useApi<RemoteBackupStatus>(
    () => api.remoteBackupStatus(),
    [],
  );
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleRunNow() {
    if (running || !canRun || !data?.configured) return;
    setRunning(true);
    setRunError(null);
    setNotice(null);
    try {
      const result = await api.runRemoteBackup();
      const prunedCount = result.pruned_count ?? 0;
      const prunedNote = prunedCount > 0 ? ` Pruned ${prunedCount} older archive(s).` : '';
      setNotice(
        `Backup uploaded (${formatBytes(result.uploaded_size_bytes)}).${prunedNote}`,
      );
      reload();
    } catch (err) {
      setRunError(errorMessage(err));
      reload();
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="section" id="cloud-backup" aria-labelledby="cloud-backup-heading">
      <h3 className="serif" id="cloud-backup-heading">
        Scheduled cloud backup
      </h3>
      <p className="section-intro muted">
        Automated off-site backups to Backblaze B2 or any S3-compatible bucket.
      </p>

      {loading && <Loading label="Loading cloud backup status..." />}
      {!loading && error && <ErrorNote message={error} />}
      {!loading && data && (
        <div className="app-updates-card">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem', flexWrap: 'wrap' }}>
            <div>
              <strong>{data.provider_hint}</strong>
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
              <dt className="muted">Schedule</dt>
              <dd className="fig">Daily at {data.schedule_time_ist} IST</dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Retention</dt>
              <dd className="fig">{data.retention_count} backup(s)</dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Last backup</dt>
              <dd className="fig">
                {data.last_run_at ? formatDateTime(data.last_run_at) : 'Never'}
              </dd>
            </div>
            <div className="kv-row">
              <dt className="muted">Last archive size</dt>
              <dd className="fig">
                {data.last_size_bytes !== null && data.last_size_bytes !== undefined
                  ? formatBytes(data.last_size_bytes)
                  : 'None'}
              </dd>
            </div>
          </dl>

          {data.last_status === 'error' && data.last_error && (
            <ErrorNote message={`Last backup failed: ${data.last_error}`} />
          )}

          {!data.configured && (
            <p className="hint" style={{ marginTop: '0.75rem' }}>
              Configure <code>WT_BACKUP_S3_ENDPOINT_URL</code>, <code>WT_BACKUP_S3_BUCKET</code>,{' '}
              <code>WT_BACKUP_S3_ACCESS_KEY_ID</code>, and <code>WT_BACKUP_S3_SECRET_ACCESS_KEY</code>{' '}
              to enable uploads. Example Backblaze B2 endpoint:{' '}
              <code>https://s3.us-west-004.backblazeb2.com</code>.
            </p>
          )}

          {runError && <ErrorNote message={runError} />}
          {notice && <Notice>{notice}</Notice>}

          {canRun && data.configured && (
            <div className="form-actions" style={{ marginTop: '0.75rem' }}>
              <button
                type="button"
                className="btn"
                onClick={handleRunNow}
                disabled={running}
              >
                {running ? 'Running backup...' : 'Run backup now'}
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
