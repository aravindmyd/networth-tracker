import { useEffect, useState, type FormEvent } from 'react';
import { api, errorMessage, type BackupConfig, type RemoteBackupStatus } from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ErrorNote, Loading, Notice } from './ui';

type BackupPreset = {
  id: 'b2' | 's3' | 'r2' | 'custom';
  label: string;
  endpointUrl: string;
  region: string;
  placeholder: string;
};

const BACKUP_PRESETS: BackupPreset[] = [
  {
    id: 'b2',
    label: 'Backblaze B2',
    endpointUrl: 'https://s3.us-west-004.backblazeb2.com',
    region: 'us-west-004',
    placeholder: 'https://s3.us-west-004.backblazeb2.com',
  },
  {
    id: 's3',
    label: 'AWS S3',
    endpointUrl: 'https://s3.ap-south-1.amazonaws.com',
    region: 'ap-south-1',
    placeholder: 'https://s3.ap-south-1.amazonaws.com',
  },
  {
    id: 'r2',
    label: 'Cloudflare R2',
    endpointUrl: '',
    region: 'auto',
    placeholder: 'https://<account-id>.r2.cloudflarestorage.com',
  },
  {
    id: 'custom',
    label: 'Custom S3',
    endpointUrl: '',
    region: 'us-east-1',
    placeholder: 'https://s3.example.com',
  },
];

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return 'Unknown';
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  const mb = kb / 1024;
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

function sourceLabel(source: 'ui' | 'env' | 'none' | undefined): string | null {
  if (source === 'ui') return 'UI';
  if (source === 'env') return '.env';
  return null;
}

function statusBadge(
  status: RemoteBackupStatus,
  panelOn: boolean,
): { label: string; className: string } {
  if (!panelOn && !status.configured) {
    return { label: 'Not configured', className: 'status-pill status-muted' };
  }
  if (!panelOn) {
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

  const [panelOn, setPanelOn] = useState(false);
  const [configOpen, setConfigOpen] = useState(false);
  const [configLoading, setConfigLoading] = useState(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configNotice, setConfigNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [toggling, setToggling] = useState(false);

  const [configSource, setConfigSource] = useState<BackupConfig['source']>('none');
  const [hasSecretKey, setHasSecretKey] = useState(false);
  const [endpointUrl, setEndpointUrl] = useState('');
  const [region, setRegion] = useState('us-west-004');
  const [bucket, setBucket] = useState('');
  const [prefix, setPrefix] = useState('wealth-tracker/backups');
  const [accessKeyId, setAccessKeyId] = useState('');
  const [secretAccessKey, setSecretAccessKey] = useState('');
  const [scheduleTimeIst, setScheduleTimeIst] = useState('02:00');
  const [retentionCount, setRetentionCount] = useState('14');
  const [includeMedia, setIncludeMedia] = useState(true);
  const [enabled, setEnabled] = useState(true);
  const [endpointPlaceholder, setEndpointPlaceholder] = useState(
    BACKUP_PRESETS[0].placeholder,
  );

  useEffect(() => {
    if (!data) return;
    setPanelOn(Boolean(data.configured && data.enabled));
    setConfigSource(data.source ?? 'none');
    setScheduleTimeIst(data.schedule_time_ist || '02:00');
    setRetentionCount(String(data.retention_count ?? 14));
    setIncludeMedia(Boolean(data.include_media));
  }, [data]);

  function applyConfigToForm(cfg: BackupConfig) {
    setConfigSource(cfg.source);
    setHasSecretKey(Boolean(cfg.has_secret_key));
    setEndpointUrl(cfg.endpoint_url ?? '');
    setRegion(cfg.region || 'us-east-1');
    setBucket(cfg.bucket ?? '');
    setPrefix(cfg.prefix ?? 'wealth-tracker/backups');
    setAccessKeyId(cfg.access_key_id ?? '');
    setSecretAccessKey('');
    setScheduleTimeIst(cfg.schedule_time_ist || '02:00');
    setRetentionCount(String(cfg.retention_count ?? 14));
    setIncludeMedia(Boolean(cfg.include_media));
    setEnabled(cfg.source === 'none' ? true : Boolean(cfg.enabled));
  }

  function applyPreset(preset: BackupPreset) {
    setEndpointPlaceholder(preset.placeholder);
    if (preset.endpointUrl) {
      setEndpointUrl(preset.endpointUrl);
    } else if (preset.id === 'r2') {
      setEndpointUrl('');
    }
    setRegion(preset.region);
    setConfigError(null);
    setConfigNotice(null);
  }

  async function loadBackupConfig() {
    setConfigError(null);
    setConfigLoading(true);
    try {
      const cfg = await api.backupConfig();
      applyConfigToForm(cfg);
      return cfg;
    } catch (err) {
      setConfigError(errorMessage(err));
      return null;
    } finally {
      setConfigLoading(false);
    }
  }

  async function openConfigEditor() {
    setPanelOn(true);
    setConfigOpen(true);
    setConfigNotice(null);
    await loadBackupConfig();
  }

  async function handleToggle(next: boolean) {
    if (toggling || !canRun) return;
    setRunError(null);
    setNotice(null);
    setConfigError(null);
    setConfigNotice(null);

    if (next) {
      setPanelOn(true);
      const cfg = await loadBackupConfig();
      if (!cfg) return;
      if (cfg.source === 'ui' && cfg.endpoint_url && cfg.bucket && cfg.access_key_id && cfg.has_secret_key) {
        if (!cfg.enabled) {
          setToggling(true);
          try {
            const updated = await api.saveBackupConfig({
              enabled: true,
              endpoint_url: cfg.endpoint_url,
              region: cfg.region || 'us-east-1',
              bucket: cfg.bucket,
              prefix: cfg.prefix ?? 'wealth-tracker/backups',
              access_key_id: cfg.access_key_id,
              secret_access_key: null,
              schedule_time_ist: cfg.schedule_time_ist || '02:00',
              retention_count: cfg.retention_count ?? 14,
              include_media: Boolean(cfg.include_media),
            });
            applyConfigToForm(updated);
            reload();
          } catch (err) {
            setConfigError(errorMessage(err));
          } finally {
            setToggling(false);
          }
        }
      } else if (!data?.configured) {
        setConfigOpen(true);
      }
      return;
    }

    setPanelOn(false);
    setConfigOpen(false);
    if (configSource === 'ui') {
      setToggling(true);
      try {
        const cfg = await api.backupConfig();
        if (cfg.source === 'ui' && cfg.enabled && cfg.endpoint_url && cfg.bucket && cfg.access_key_id) {
          const updated = await api.saveBackupConfig({
            enabled: false,
            endpoint_url: cfg.endpoint_url,
            region: cfg.region || 'us-east-1',
            bucket: cfg.bucket,
            prefix: cfg.prefix ?? 'wealth-tracker/backups',
            access_key_id: cfg.access_key_id,
            secret_access_key: null,
            schedule_time_ist: cfg.schedule_time_ist || '02:00',
            retention_count: cfg.retention_count ?? 14,
            include_media: Boolean(cfg.include_media),
          });
          applyConfigToForm(updated);
          reload();
        }
      } catch (err) {
        setConfigError(errorMessage(err));
      } finally {
        setToggling(false);
      }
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

  async function handleTestConnection() {
    if (testing) return;
    setTesting(true);
    setConfigError(null);
    setConfigNotice(null);
    try {
      const result = await api.testBackupConfig({
        endpoint_url: endpointUrl.trim() || undefined,
        region: region.trim() || undefined,
        bucket: bucket.trim() || undefined,
        prefix: prefix.trim(),
        access_key_id: accessKeyId.trim() || undefined,
        secret_access_key: secretAccessKey.trim() || undefined,
      });
      if (result.ok) {
        const provider = result.provider_hint ? ` (${result.provider_hint})` : '';
        setConfigNotice(
          `Connection succeeded${provider}. Bucket is reachable.`,
        );
      } else {
        setConfigError(result.error || 'Connection test failed.');
      }
    } catch (err) {
      setConfigError(errorMessage(err));
    } finally {
      setTesting(false);
    }
  }

  async function handleSaveConfig(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setConfigError(null);
    setConfigNotice(null);
    try {
      const parsedRetention = Number.parseInt(retentionCount, 10);
      const updated = await api.saveBackupConfig({
        enabled,
        endpoint_url: endpointUrl.trim(),
        region: region.trim() || 'us-east-1',
        bucket: bucket.trim(),
        prefix: prefix.trim(),
        access_key_id: accessKeyId.trim(),
        secret_access_key: secretAccessKey.trim() ? secretAccessKey.trim() : null,
        schedule_time_ist: scheduleTimeIst.trim() || '02:00',
        retention_count: Number.isFinite(parsedRetention) ? parsedRetention : 14,
        include_media: includeMedia,
      });
      applyConfigToForm(updated);
      setPanelOn(Boolean(updated.enabled));
      setConfigNotice('Cloud backup settings saved. Secret access key is encrypted at rest.');
      reload();
    } catch (err) {
      setConfigError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function handleClearConfig() {
    if (clearing || configSource !== 'ui') return;
    setClearing(true);
    setConfigError(null);
    setConfigNotice(null);
    try {
      const fallback = await api.deleteBackupConfig();
      applyConfigToForm(fallback);
      setPanelOn(Boolean(fallback.source === 'env' && fallback.enabled));
      setConfigNotice(
        fallback.source === 'env'
          ? 'Saved UI settings cleared. Falling back to .env configuration.'
          : 'Saved UI settings cleared.',
      );
      reload();
    } catch (err) {
      setConfigError(errorMessage(err));
    } finally {
      setClearing(false);
    }
  }

  const activeSource = data ? sourceLabel(data.source) : null;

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
                Automated off-site backups to Backblaze B2, AWS S3, Cloudflare R2, or any
                S3-compatible bucket.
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
                <span className={statusBadge(data, panelOn).className}>
                  {statusBadge(data, panelOn).label}
                </span>
                {activeSource && <span className="tag">{activeSource}</span>}
              </div>
              <p className="settings-integ-desc">
                Automated off-site backups to Backblaze B2, AWS S3, Cloudflare R2, or any
                S3-compatible bucket.
              </p>
            </div>

            {canRun && (
              <div className="settings-integ-head-controls">
                {!data.configured && !configOpen && (
                  <button
                    type="button"
                    className="btn-outline btn-sm"
                    onClick={() => void openConfigEditor()}
                  >
                    Configure cloud backup
                  </button>
                )}
                <label className={`wt-switch${toggling ? ' is-disabled' : ''}`}>
                  <input
                    type="checkbox"
                    className="wt-switch-input"
                    aria-label="Enable scheduled cloud backup"
                    checked={panelOn}
                    disabled={toggling}
                    onChange={(e) => void handleToggle(e.target.checked)}
                  />
                  <span className="wt-switch-track" aria-hidden="true">
                    <span className="wt-switch-thumb" />
                  </span>
                  <span className="wt-switch-label">{panelOn ? 'On' : 'Off'}</span>
                </label>
              </div>
            )}
          </div>

          {panelOn && (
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

                {canRun && (
                  <div className="settings-integ-toolbar">
                    {data.configured && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => void handleRunNow()}
                        disabled={running}
                      >
                        {running ? 'Running backup...' : 'Run backup now'}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn-outline"
                      onClick={() =>
                        configOpen ? setConfigOpen(false) : void openConfigEditor()
                      }
                      aria-expanded={configOpen}
                    >
                      {configOpen ? 'Hide settings' : 'Edit settings'}
                    </button>
                  </div>
                )}
              </div>

              {canRun && configOpen && (
                <div className="settings-integ-editor">
                  <div className="settings-integ-editor-head">
                    <h4 className="settings-integ-editor-title">Cloud backup settings</h4>
                    <span className="tag">
                      {configSource === 'ui'
                        ? 'Saved in UI'
                        : configSource === 'env'
                          ? 'Using .env fallback'
                          : 'Not saved'}
                    </span>
                  </div>

                  {configLoading && <Loading label="Loading cloud backup configuration..." />}
                  {!configLoading && (
                    <form className="form" onSubmit={(e) => void handleSaveConfig(e)} noValidate>
                      <div className="settings-integ-presets">
                        <span className="settings-integ-presets-label">Provider preset</span>
                        <div className="pills" role="group" aria-label="Cloud backup provider presets">
                          {BACKUP_PRESETS.map((preset) => {
                            const active = Boolean(
                              (preset.id === 'b2' && endpointUrl.includes('backblazeb2')) ||
                                (preset.id === 's3' && endpointUrl.includes('amazonaws.com')) ||
                                (preset.id === 'r2' &&
                                  endpointUrl.includes('r2.cloudflarestorage.com')),
                            );
                            return (
                              <button
                                key={preset.id}
                                type="button"
                                className={`pill${active ? ' current' : ''}`}
                                aria-pressed={active}
                                onClick={() => applyPreset(preset)}
                              >
                                {preset.label}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      <div className="form-grid">
                        <label className="field">
                          <span className="field-label">Endpoint URL</span>
                          <input
                            className="input"
                            type="url"
                            value={endpointUrl}
                            onChange={(e) => setEndpointUrl(e.target.value)}
                            placeholder={endpointPlaceholder}
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Bucket</span>
                          <input
                            className="input"
                            type="text"
                            value={bucket}
                            onChange={(e) => setBucket(e.target.value)}
                            placeholder="my-wealth-backups"
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Prefix</span>
                          <input
                            className="input"
                            type="text"
                            value={prefix}
                            onChange={(e) => setPrefix(e.target.value)}
                            placeholder="wealth-tracker/backups"
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Region</span>
                          <input
                            className="input"
                            type="text"
                            value={region}
                            onChange={(e) => setRegion(e.target.value)}
                            placeholder="us-west-004"
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Access key ID</span>
                          <input
                            className="input"
                            type="text"
                            autoComplete="off"
                            value={accessKeyId}
                            onChange={(e) => setAccessKeyId(e.target.value)}
                            placeholder="Enter access key ID"
                            required
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Secret access key</span>
                          <input
                            className="input"
                            type="password"
                            autoComplete="new-password"
                            value={secretAccessKey}
                            onChange={(e) => setSecretAccessKey(e.target.value)}
                            placeholder={
                              hasSecretKey
                                ? 'Saved (leave blank to keep)'
                                : 'Enter secret access key'
                            }
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Schedule (IST HH:MM)</span>
                          <input
                            className="input fig"
                            type="text"
                            value={scheduleTimeIst}
                            onChange={(e) => setScheduleTimeIst(e.target.value)}
                            placeholder="02:00"
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Retention count</span>
                          <input
                            className="input fig"
                            type="number"
                            min={1}
                            max={365}
                            value={retentionCount}
                            onChange={(e) => setRetentionCount(e.target.value)}
                          />
                        </label>
                      </div>

                      <div className="form-checks">
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={enabled}
                            onChange={(e) => setEnabled(e.target.checked)}
                          />
                          <span>Enable scheduled uploads</span>
                        </label>
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={includeMedia}
                            onChange={(e) => setIncludeMedia(e.target.checked)}
                          />
                          <span>Include uploaded media (zip archive)</span>
                        </label>
                      </div>

                      <p className="hint" style={{ margin: 0 }}>
                        Settings saved here are stored encrypted in the database and override{' '}
                        <code>WT_BACKUP_S3_*</code> environment variables.
                      </p>

                      {configError && <ErrorNote message={configError} />}
                      {configNotice && <Notice>{configNotice}</Notice>}

                      <div className="settings-integ-actions">
                        <div className="settings-integ-actions-primary">
                          <button
                            type="submit"
                            className="btn"
                            disabled={saving || testing || clearing}
                          >
                            {saving ? 'Saving...' : 'Save settings'}
                          </button>
                          <button
                            type="button"
                            className="btn-outline"
                            onClick={() => void handleTestConnection()}
                            disabled={saving || testing || clearing}
                          >
                            {testing ? 'Testing...' : 'Test connection'}
                          </button>
                          <button
                            type="button"
                            className="btn-quiet"
                            onClick={() => setConfigOpen(false)}
                            disabled={saving || testing || clearing}
                          >
                            Cancel
                          </button>
                        </div>
                        {configSource === 'ui' && (
                          <button
                            type="button"
                            className="btn-quiet"
                            onClick={() => void handleClearConfig()}
                            disabled={saving || testing || clearing}
                          >
                            {clearing ? 'Clearing...' : 'Clear saved config'}
                          </button>
                        )}
                      </div>
                    </form>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
