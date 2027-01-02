import { useState, type FormEvent } from 'react';
import { api, errorMessage, type ImapConfig, type IngestStatus, type SlmConfig } from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ErrorNote, Loading, Notice } from './ui';

type SlmPreset = {
  id: 'sidecar' | 'host' | 'custom';
  label: string;
  baseUrl: string;
};

const SLM_PRESETS: SlmPreset[] = [
  { id: 'sidecar', label: 'Ollama (sidecar)', baseUrl: 'http://ollama:11434/v1' },
  { id: 'host', label: 'Ollama (host)', baseUrl: 'http://host.docker.internal:11434/v1' },
  { id: 'custom', label: 'Custom', baseUrl: '' },
];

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

  const [slmOpen, setSlmOpen] = useState(false);
  const [slmLoading, setSlmLoading] = useState(false);
  const [slmError, setSlmError] = useState<string | null>(null);
  const [slmNotice, setSlmNotice] = useState<string | null>(null);
  const [slmSaving, setSlmSaving] = useState(false);
  const [slmTesting, setSlmTesting] = useState(false);
  const [slmClearing, setSlmClearing] = useState(false);
  const [slmSource, setSlmSource] = useState<SlmConfig['source']>('none');
  const [slmHasApiKey, setSlmHasApiKey] = useState(false);
  const [slmBaseUrl, setSlmBaseUrl] = useState('http://ollama:11434/v1');
  const [slmModel, setSlmModel] = useState('qwen2.5:1.5b');
  const [slmApiKey, setSlmApiKey] = useState('');
  const [slmTimeout, setSlmTimeout] = useState('15');
  const [slmEnabled, setSlmEnabled] = useState(false);

  function applySlmToForm(cfg: SlmConfig) {
    setSlmSource(cfg.source ?? 'none');
    setSlmHasApiKey(Boolean(cfg.has_api_key));
    setSlmBaseUrl(cfg.base_url ?? 'http://ollama:11434/v1');
    setSlmModel(cfg.model || 'qwen2.5:1.5b');
    setSlmApiKey('');
    setSlmTimeout(String(cfg.timeout_seconds ?? 15));
    setSlmEnabled(Boolean(cfg.enabled));
  }

  async function toggleSlmForm() {
    if (slmOpen) {
      setSlmOpen(false);
      return;
    }
    setSlmOpen(true);
    setSlmError(null);
    setSlmNotice(null);
    setSlmLoading(true);
    try {
      const cfg = await api.slmConfig();
      applySlmToForm(cfg);
    } catch (err) {
      setSlmError(errorMessage(err));
    } finally {
      setSlmLoading(false);
    }
  }

  async function handleTestSlm() {
    if (slmTesting) return;
    setSlmTesting(true);
    setSlmError(null);
    setSlmNotice(null);
    try {
      const parsedTimeout = Number.parseFloat(slmTimeout);
      const result = await api.testSlmConfig({
        base_url: slmBaseUrl.trim() || undefined,
        model: slmModel.trim() || undefined,
        api_key: slmApiKey.trim() || undefined,
        timeout_seconds: Number.isFinite(parsedTimeout) ? parsedTimeout : undefined,
      });
      if (result.ok && result.sample_parsed) {
        const s = result.sample_parsed;
        const rupees = (s.amount_paise / 100).toFixed(2);
        setSlmNotice(
          `Model test succeeded in ${result.latency_ms ?? 0} ms. Parsed ${s.direction} of Rs. ${rupees} at ${s.merchant}.`,
        );
      } else {
        setSlmError(result.error || 'Model test failed.');
      }
    } catch (err) {
      setSlmError(errorMessage(err));
    } finally {
      setSlmTesting(false);
    }
  }

  async function handleSaveSlm(event: FormEvent) {
    event.preventDefault();
    if (slmSaving) return;
    setSlmSaving(true);
    setSlmError(null);
    setSlmNotice(null);
    try {
      const parsedTimeout = Number.parseFloat(slmTimeout);
      const updated = await api.saveSlmConfig({
        enabled: slmEnabled,
        base_url: slmBaseUrl.trim(),
        model: slmModel.trim() || 'qwen2.5:1.5b',
        api_key: slmApiKey.trim() ? slmApiKey.trim() : null,
        timeout_seconds: Number.isFinite(parsedTimeout) ? parsedTimeout : 15,
      });
      applySlmToForm(updated);
      setSlmNotice('Local SLM parser settings saved.');
    } catch (err) {
      setSlmError(errorMessage(err));
    } finally {
      setSlmSaving(false);
    }
  }

  async function handleClearSlm() {
    if (slmClearing || slmSource !== 'ui') return;
    setSlmClearing(true);
    setSlmError(null);
    setSlmNotice(null);
    try {
      const fallback = await api.deleteSlmConfig();
      applySlmToForm(fallback);
      setSlmNotice(
        fallback.source === 'env'
          ? 'Saved SLM settings cleared. Falling back to .env configuration.'
          : 'Saved SLM settings cleared.',
      );
    } catch (err) {
      setSlmError(errorMessage(err));
    } finally {
      setSlmClearing(false);
    }
  }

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

          {canSync && (
            <div style={{ marginTop: '1rem', paddingTop: '0.9rem', borderTop: '1px solid var(--border)' }}>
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
                  <strong>Optional local SLM parser</strong>
                  <p className="muted" style={{ margin: '0.2rem 0 0', fontSize: '0.88em' }}>
                    Fallback for unusual bank formats using Ollama or an OpenAI-compatible
                    endpoint. OTP and security alerts never leave memory.
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={toggleSlmForm}
                  style={{ minHeight: '40px' }}
                >
                  {slmOpen ? 'Hide SLM settings' : 'Configure SLM'}
                </button>
              </div>

              {slmOpen && (
                <div style={{ marginTop: '0.9rem' }}>
                  {slmLoading && <Loading label="Loading SLM configuration..." />}
                  {!slmLoading && (
                    <form onSubmit={handleSaveSlm} noValidate>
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
                          Endpoint preset:
                        </span>
                        {SLM_PRESETS.map((preset) => (
                          <button
                            key={preset.id}
                            type="button"
                            className={
                              preset.baseUrl && slmBaseUrl === preset.baseUrl
                                ? 'btn btn-secondary'
                                : 'btn btn-ghost'
                            }
                            onClick={() => {
                              setSlmBaseUrl(preset.baseUrl);
                              setSlmError(null);
                            }}
                            style={{ minHeight: '40px', padding: '0 0.85rem' }}
                          >
                            {preset.label}
                          </button>
                        ))}
                      </div>

                      <div className="form-grid">
                        <label className="field">
                          <span className="field-label">Base URL</span>
                          <input
                            className="input"
                            type="url"
                            value={slmBaseUrl}
                            onChange={(e) => setSlmBaseUrl(e.target.value)}
                            placeholder="http://ollama:11434/v1"
                            required
                            style={{ minHeight: '40px' }}
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Model</span>
                          <input
                            className="input"
                            type="text"
                            value={slmModel}
                            onChange={(e) => setSlmModel(e.target.value)}
                            placeholder="qwen2.5:1.5b"
                            required
                            style={{ minHeight: '40px' }}
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">API key (optional)</span>
                          <input
                            className="input"
                            type="password"
                            autoComplete="new-password"
                            value={slmApiKey}
                            onChange={(e) => setSlmApiKey(e.target.value)}
                            placeholder={
                              slmHasApiKey ? 'Saved (leave blank to keep)' : 'Optional bearer token'
                            }
                            style={{ minHeight: '40px' }}
                          />
                        </label>
                        <label className="field">
                          <span className="field-label">Timeout (seconds)</span>
                          <input
                            className="input fig"
                            type="number"
                            min={2}
                            max={60}
                            step={1}
                            value={slmTimeout}
                            onChange={(e) => setSlmTimeout(e.target.value)}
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
                          checked={slmEnabled}
                          onChange={(e) => setSlmEnabled(e.target.checked)}
                        />
                        <span>Enable SLM fallback when regex does not match</span>
                      </label>

                      {slmError && <ErrorNote message={slmError} />}
                      {slmNotice && <Notice>{slmNotice}</Notice>}

                      <div className="form-actions" style={{ marginTop: '0.9rem', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={handleTestSlm}
                          disabled={slmTesting}
                          style={{ minHeight: '40px' }}
                        >
                          {slmTesting ? 'Testing...' : 'Test model'}
                        </button>
                        <button
                          type="submit"
                          className="btn"
                          disabled={slmSaving}
                          style={{ minHeight: '40px' }}
                        >
                          {slmSaving ? 'Saving...' : 'Save SLM settings'}
                        </button>
                        {slmSource === 'ui' && (
                          <button
                            type="button"
                            className="btn btn-ghost"
                            onClick={handleClearSlm}
                            disabled={slmClearing}
                            style={{ minHeight: '40px' }}
                          >
                            {slmClearing ? 'Clearing...' : 'Clear'}
                          </button>
                        )}
                      </div>
                    </form>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
