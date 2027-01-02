import { useEffect, useState } from 'react';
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

function statusBadge(
  status: RemoteBackupStatus,
  expanded: boolean,
): { label: string; className: string } {
  if (!expanded && !status.enabled) {
    return { label: 'Off', className: 'status-pill status-muted' };
  }
  if (!status.configured) {
    return { label: 'Not configured', className: 'status-pill status-muted' };
  }
  if (status.last_status === 'ok') {
    return { label: 'Healthy', className: 'status-pill status-active' };
  }
  if (status.last_status === 'error') {
    return { label: 'Error', className: 'status-pill status-overdue' };
  }
  if (!status.enabled) {
    return { label: 'Off', className: 'status-pill status-muted' };
  }
  return { label: 'Never run', className: 'status-pill status-paused' };
}

export function ScheduledCloudBackupCard({ canRun }: { canRun: boolean }) {
  const { data, loading, error, reload } = useApi<RemoteBackupStatus>(
    () => api.remoteBackupStatus(),
    [],
  );
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [panelEnabled, setPanelEnabled] = useState<boolean>(false);
  const [editorOpen, setEditorOpen] = useState<boolean>(false);

  useEffect(() => {
    if (!data) return;
    setPanelEnabled(Boolean(data.configured && data.enabled));
  }, [data]);

  function handleToggle(next: boolean) {
    setPanelEnabled(next);
    if (next && data && !data.configured) {
      setEditorOpen(true);
    }
    if (!next) {
      setEditorOpen(false);
    }
  }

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
      {loading && <Loading label="Loading cloud backup status..." />}
      {!loading && error && (
        <div className="settings-integ-card">
          <div className="settings-integ-head">
            <div className="settings-integ-head-main">
              <div className="settings-integ-title-row">
                <h3 className="settings-integ-title" id="cloud-backup-heading">
                  Scheduled cloud backup
                </h3>
                <span className="status-pill status-overdue">Error</span>
              </div>
              <p className="settings-integ-desc">
                Automated off-site backups to Backblaze B2 or any S3-compatible bucket.
              </p>
            </div>
          </div>
          <div className="settings-integ-body">
            <ErrorNote message={error} />
          </div>
        </div>
      )}

      {!loading && data && (
        <div className="settings-integ-card">
          <div className="settings-integ-head">
            <div className="settings-integ-head-main">
              <div className="settings-integ-title-row">
                <h3 className="settings-integ-title" id="cloud-backup-heading">
                  Scheduled cloud backup
                </h3>
                <span className={statusBadge(data, panelEnabled).className}>
                  {statusBadge(data, panelEnabled).label}
                </span>
                {data.configured && <span className="tag">.env</span>}
              </div>
              <p className="settings-integ-desc">
                Automated off-site backups to Backblaze B2 or any S3-compatible bucket.
              </p>
            </div>

            <div className="settings-integ-head-controls">
              <label className="wt-switch" aria-label="Toggle scheduled cloud backup details">
                <input
                  type="checkbox"
                  className="wt-switch-input"
                  checked={panelEnabled}
                  onChange={(e) => handleToggle(e.target.checked)}
                />
                <span className="wt-switch-track" aria-hidden="true">
                  <span className="wt-switch-thumb" />
                </span>
                <span className="wt-switch-label">{panelEnabled ? 'On' : 'Off'}</span>
              </label>
            </div>
          </div>

          {panelEnabled && (
            <>
              <div className="settings-integ-body">
                <dl className="settings-integ-summary-grid">
                  <div className="settings-integ-summary-item">
                    <dt>Provider</dt>
                    <dd>{data.provider_hint || 'S3-compatible'}</dd>
                  </div>
                  <div className="settings-integ-summary-item">
                    <dt>Schedule</dt>
                    <dd className="fig">Daily at {data.schedule_time_ist} IST</dd>
                  </div>
                  <div className="settings-integ-summary-item">
                    <dt>Retention</dt>
                    <dd className="fig">{data.retention_count} backup(s)</dd>
                  </div>
                  <div className="settings-integ-summary-item">
                    <dt>Last backup</dt>
                    <dd className="fig">
                      {data.last_run_at ? formatDateTime(data.last_run_at) : 'Never'}
                    </dd>
                  </div>
                  <div className="settings-integ-summary-item">
                    <dt>Last archive size</dt>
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

                {runError && <ErrorNote message={runError} />}
                {notice && <Notice>{notice}</Notice>}

                <div className="settings-integ-toolbar">
                  {canRun && data.configured && (
                    <button
                      type="button"
                      className="btn"
                      onClick={handleRunNow}
                      disabled={running}
                    >
                      {running ? 'Running backup...' : 'Run backup now'}
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn-outline"
                    onClick={() => setEditorOpen((prev) => !prev)}
                    aria-expanded={editorOpen}
                  >
                    {editorOpen ? 'Hide settings' : 'Edit settings'}
                  </button>
                </div>
              </div>

              {editorOpen && (
                <div className="settings-integ-editor">
                  <div className="settings-integ-editor-head">
                    <h4 className="settings-integ-editor-title">Cloud backup configuration</h4>
                    <span className="tag">Server environment</span>
                  </div>

                  <p className="hint" style={{ margin: 0 }}>
                    Remote backup credentials and schedule are managed via server environment
                    variables. Set these in your deployment environment and restart the server:
                  </p>

                  <ul className="settings-integ-env-list">
                    <li>
                      <code>WT_BACKUP_S3_ENDPOINT_URL</code> (example Backblaze B2:{' '}
                      <code>https://s3.us-west-004.backblazeb2.com</code>)
                    </li>
                    <li>
                      <code>WT_BACKUP_S3_BUCKET</code> (target bucket name)
                    </li>
                    <li>
                      <code>WT_BACKUP_S3_ACCESS_KEY_ID</code> (access key ID)
                    </li>
                    <li>
                      <code>WT_BACKUP_S3_SECRET_ACCESS_KEY</code> (secret access key)
                    </li>
                  </ul>

                  <div className="settings-integ-actions">
                    <div className="settings-integ-actions-primary">
                      <button
                        type="button"
                        className="btn-quiet"
                        onClick={() => setEditorOpen(false)}
                      >
                        Close
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
