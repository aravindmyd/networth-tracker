import { useState, type FormEvent } from 'react';
import { api, errorMessage, type ImapConfig, type IngestStatus } from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ErrorNote, Loading, Notice } from './ui';

type ProviderPreset = {
  id: 'gmail' | 'fastmail' | 'outlook' | 'custom';
  label: string;
  host: string;
  port: number;
};

const PROVIDER_PRESETS: ProviderPreset[] = [
  { id: 'gmail', label: 'Gmail', host: 'imap.gmail.com', port: 993 },
  { id: 'fastmail', label: 'Fastmail', host: 'imap.fastmail.com', port: 993 },
  { id: 'outlook', label: 'Outlook', host: 'outlook.office365.com', port: 993 },
  { id: 'custom', label: 'Custom', host: '', port: 993 },
];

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

function sourceLabel(source: IngestStatus['source']): string | null {
  if (source === 'ui') return 'UI';
  if (source === 'env') return '.env';
  return null;
}

export function EmailIngestCard({ canSync }: { canSync: boolean }) {
  const { data, loading, error, reload } = useApi<IngestStatus>(
    () => api.ingestStatus(),
    [],
  );
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [configOpen, setConfigOpen] = useState(false);
  const [configLoading, setConfigLoading] = useState(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configNotice, setConfigNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [clearing, setClearing] = useState(false);

  const [configSource, setConfigSource] = useState<ImapConfig['source']>('none');
  const [hasPassword, setHasPassword] = useState(false);
  const [host, setHost] = useState('');
  const [port, setPort] = useState('993');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [folder, setFolder] = useState('INBOX');
  const [pollInterval, setPollInterval] = useState('15');
  const [lookbackDays, setLookbackDays] = useState('7');
  const [senderAllowlist, setSenderAllowlist] = useState('');
  const [enabled, setEnabled] = useState(true);

  function applyConfigToForm(cfg: ImapConfig) {
    setConfigSource(cfg.source);
    setHasPassword(Boolean(cfg.has_password));
    setHost(cfg.host ?? '');
    setPort(String(cfg.port ?? 993));
    setUsername(cfg.username ?? '');
    setPassword('');
    setFolder(cfg.folder || 'INBOX');
    setPollInterval(String(cfg.poll_interval_minutes ?? 15));
    setLookbackDays(String(cfg.lookback_days ?? 7));
    setSenderAllowlist(cfg.sender_allowlist ?? '');
    setEnabled(cfg.source === 'none' ? true : Boolean(cfg.enabled));
  }

  async function openConfigForm() {
    if (configOpen) {
      setConfigOpen(false);
      return;
    }
    setConfigOpen(true);
    setConfigError(null);
    setConfigNotice(null);
    setConfigLoading(true);
    try {
      const cfg = await api.ingestConfig();
      applyConfigToForm(cfg);
    } catch (err) {
      setConfigError(errorMessage(err));
    } finally {
      setConfigLoading(false);
    }
  }

  function applyPreset(preset: ProviderPreset) {
    setHost(preset.host);
    setPort(String(preset.port));
    setConfigError(null);
  }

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

  async function handleTestConnection() {
    if (testing) return;
    setTesting(true);
    setConfigError(null);
    setConfigNotice(null);
    try {
      const parsedPort = Number.parseInt(port, 10);
      const result = await api.testIngestConfig({
        host: host.trim() || undefined,
        port: Number.isFinite(parsedPort) ? parsedPort : undefined,
        username: username.trim() || undefined,
        password: password.trim() || undefined,
        folder: folder.trim() || 'INBOX',
      });
      if (result.ok) {
        setConfigNotice(
          `Connection succeeded (read-only). Found ${result.message_count ?? 0} message(s) in ${result.folder ?? folder}.`,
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
      const parsedPort = Number.parseInt(port, 10);
      const parsedInterval = Number.parseInt(pollInterval, 10);
      const parsedLookback = Number.parseInt(lookbackDays, 10);
      const updated = await api.saveIngestConfig({
        enabled,
        host: host.trim(),
        port: Number.isFinite(parsedPort) ? parsedPort : 993,
        username: username.trim(),
        password: password.trim() ? password.trim() : null,
        folder: folder.trim() || 'INBOX',
        poll_interval_minutes: Number.isFinite(parsedInterval) ? parsedInterval : 15,
        lookback_days: Number.isFinite(parsedLookback) ? parsedLookback : 7,
        sender_allowlist: senderAllowlist.trim() || null,
      });
      applyConfigToForm(updated);
      setConfigNotice('Email ingest settings saved. App password is encrypted at rest.');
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
      const fallback = await api.deleteIngestConfig();
      applyConfigToForm(fallback);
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
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
              <strong>IMAP folder: {data.folder}</strong>
              {activeSource && <span className="badge">{activeSource}</span>}
              {!data.enabled && data.configured && (
                <span className="muted" style={{ fontSize: '0.9em' }}>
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

          {!data.configured && !configOpen && (
            <p className="hint" style={{ marginTop: '0.75rem' }}>
              Configure IMAP below using a read-only App Password (Gmail, Fastmail, or Outlook),
              or set <code>WT_IMAP_*</code> environment variables. You can also push SMS alerts to{' '}
              <code>POST /api/v1/ingest/message</code>.
            </p>
          )}

          {syncError && <ErrorNote message={syncError} />}
          {notice && <Notice>{notice}</Notice>}

          {canSync && (
            <div className="form-actions" style={{ marginTop: '0.75rem', flexWrap: 'wrap' }}>
              {data.configured && (
                <button
                  type="button"
                  className="btn"
                  onClick={handleSyncNow}
                  disabled={syncing}
                  style={{ minHeight: '40px' }}
                >
                  {syncing ? 'Syncing...' : 'Sync now'}
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                onClick={openConfigForm}
                style={{ minHeight: '40px' }}
              >
                {configOpen ? 'Hide settings' : 'Configure email ingest'}
              </button>
            </div>
          )}

          {canSync && configOpen && (
            <div style={{ marginTop: '1rem', paddingTop: '1rem', borderTop: '1px solid var(--border)' }}>
              {configLoading && <Loading label="Loading IMAP configuration..." />}
              {!configLoading && (
                <form onSubmit={handleSaveConfig} noValidate>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.5rem',
                      flexWrap: 'wrap',
                      marginBottom: '0.9rem',
                    }}
                  >
                    <span className="muted" style={{ fontSize: '0.88em' }}>
                      Provider preset:
                    </span>
                    {PROVIDER_PRESETS.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        className={
                          preset.host && host === preset.host
                            ? 'btn btn-secondary'
                            : 'btn btn-ghost'
                        }
                        onClick={() => applyPreset(preset)}
                        style={{ minHeight: '40px', padding: '0 0.85rem' }}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <div className="form-grid">
                    <label className="field">
                      <span className="field-label">IMAP host</span>
                      <input
                        className="input"
                        type="text"
                        value={host}
                        onChange={(e) => setHost(e.target.value)}
                        placeholder="imap.gmail.com"
                        required
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Port</span>
                      <input
                        className="input fig"
                        type="number"
                        min={1}
                        max={65535}
                        value={port}
                        onChange={(e) => setPort(e.target.value)}
                        required
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Username</span>
                      <input
                        className="input"
                        type="text"
                        autoComplete="username"
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                        placeholder="you@gmail.com"
                        required
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">App password</span>
                      <input
                        className="input"
                        type="password"
                        autoComplete="new-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder={
                          hasPassword ? 'Saved (leave blank to keep)' : 'Enter app password'
                        }
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Folder / label</span>
                      <input
                        className="input"
                        type="text"
                        value={folder}
                        onChange={(e) => setFolder(e.target.value)}
                        placeholder="INBOX"
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Poll interval (min)</span>
                      <input
                        className="input fig"
                        type="number"
                        min={5}
                        max={1440}
                        value={pollInterval}
                        onChange={(e) => setPollInterval(e.target.value)}
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Lookback days</span>
                      <input
                        className="input fig"
                        type="number"
                        min={1}
                        max={30}
                        value={lookbackDays}
                        onChange={(e) => setLookbackDays(e.target.value)}
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Sender allowlist (optional)</span>
                      <input
                        className="input"
                        type="text"
                        value={senderAllowlist}
                        onChange={(e) => setSenderAllowlist(e.target.value)}
                        placeholder="hdfcbank.net, icicibank.com"
                        style={{ minHeight: '40px' }}
                      />
                    </label>
                  </div>

                  <label
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.5rem',
                      marginTop: '0.75rem',
                      minHeight: '40px',
                      cursor: 'pointer',
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={enabled}
                      onChange={(e) => setEnabled(e.target.checked)}
                    />
                    <span>Enable auto-polling</span>
                  </label>

                  {configError && <ErrorNote message={configError} />}
                  {configNotice && <Notice>{configNotice}</Notice>}

                  <div className="form-actions" style={{ marginTop: '0.9rem', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={handleTestConnection}
                      disabled={testing}
                      style={{ minHeight: '40px' }}
                    >
                      {testing ? 'Testing...' : 'Test connection'}
                    </button>
                    <button
                      type="submit"
                      className="btn"
                      disabled={saving}
                      style={{ minHeight: '40px' }}
                    >
                      {saving ? 'Saving...' : 'Save settings'}
                    </button>
                    {configSource === 'ui' && (
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={handleClearConfig}
                        disabled={clearing}
                        style={{ minHeight: '40px' }}
                      >
                        {clearing ? 'Clearing...' : 'Clear saved config'}
                      </button>
                    )}
                  </div>
                </form>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
