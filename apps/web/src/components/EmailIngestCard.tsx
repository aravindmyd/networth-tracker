import { useEffect, useState, type FormEvent } from 'react';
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

type SlmHealthState =
  | { kind: 'idle' }
  | { kind: 'ok'; latencyMs: number }
  | { kind: 'error'; error: string };

function emailStatusBadge(
  status: IngestStatus,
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
  return { label: 'Never synced', className: 'status-pill status-paused' };
}

function slmStatusBadge(params: {
  enabled: boolean;
  baseUrl: string;
  model: string;
  health: SlmHealthState;
}): { label: string; className: string } {
  if (!params.enabled) {
    return { label: 'Off', className: 'status-pill status-muted' };
  }
  if (!params.baseUrl.trim() || !params.model.trim()) {
    return { label: 'Not configured', className: 'status-pill status-muted' };
  }
  if (params.health.kind === 'ok') {
    return { label: `Healthy · ${params.health.latencyMs} ms`, className: 'status-pill status-active' };
  }
  if (params.health.kind === 'error') {
    return { label: 'Error', className: 'status-pill status-overdue' };
  }
  return { label: 'Configured', className: 'status-pill status-achieved' };
}

function sourceLabel(source: 'ui' | 'env' | 'none' | undefined): string | null {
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
  const [syncProgress, setSyncProgress] = useState<IngestStatus | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [panelOn, setPanelOn] = useState(false);
  const [configOpen, setConfigOpen] = useState(false);
  const [configLoading, setConfigLoading] = useState(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configNotice, setConfigNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [togglingEmail, setTogglingEmail] = useState(false);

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

  const [slmLoaded, setSlmLoaded] = useState(false);
  const [slmOpen, setSlmOpen] = useState(false);
  const [slmLoading, setSlmLoading] = useState(false);
  const [slmError, setSlmError] = useState<string | null>(null);
  const [slmNotice, setSlmNotice] = useState<string | null>(null);
  const [slmSaving, setSlmSaving] = useState(false);
  const [slmTesting, setSlmTesting] = useState(false);
  const [slmClearing, setSlmClearing] = useState(false);
  const [slmToggling, setSlmToggling] = useState(false);
  const [slmSource, setSlmSource] = useState<SlmConfig['source']>('none');
  const [slmHasApiKey, setSlmHasApiKey] = useState(false);
  const [slmBaseUrl, setSlmBaseUrl] = useState('http://ollama:11434/v1');
  const [slmModel, setSlmModel] = useState('qwen2.5:1.5b');
  const [slmApiKey, setSlmApiKey] = useState('');
  const [slmTimeout, setSlmTimeout] = useState('15');
  const [slmEnabled, setSlmEnabled] = useState(false);
  const [slmHealth, setSlmHealth] = useState<SlmHealthState>({ kind: 'idle' });

  useEffect(() => {
    if (!data) return;
    setPanelOn(Boolean(data.configured && data.enabled));
    setConfigSource(data.source ?? 'none');
    setFolder(data.folder || 'INBOX');
    setPollInterval(String(data.poll_interval_minutes ?? 15));
  }, [data]);

  useEffect(() => {
    if (!canSync) return;
    let active = true;
    api
      .slmConfig()
      .then((cfg) => {
        if (!active) return;
        applySlmToForm(cfg);
        setSlmLoaded(true);
      })
      .catch(() => {
        if (!active) return;
        setSlmLoaded(true);
      });
    return () => {
      active = false;
    };
  }, [canSync]);

  function applySlmToForm(cfg: SlmConfig) {
    setSlmSource(cfg.source ?? 'none');
    setSlmHasApiKey(Boolean(cfg.has_api_key));
    setSlmBaseUrl(cfg.base_url ?? 'http://ollama:11434/v1');
    setSlmModel(cfg.model || 'qwen2.5:1.5b');
    setSlmApiKey('');
    setSlmTimeout(String(cfg.timeout_seconds ?? 15));
    setSlmEnabled(Boolean(cfg.enabled));
    if (cfg.last_status === 'ok') {
      setSlmHealth({ kind: 'ok', latencyMs: cfg.last_latency_ms ?? 0 });
    } else if (cfg.last_status === 'error') {
      setSlmHealth({ kind: 'error', error: cfg.last_error || 'Last model test failed.' });
    } else {
      setSlmHealth({ kind: 'idle' });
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

  async function loadImapConfig() {
    setConfigError(null);
    setConfigLoading(true);
    try {
      const cfg = await api.ingestConfig();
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
    await loadImapConfig();
  }

  async function handleToggleEmail(next: boolean) {
    if (togglingEmail || !canSync) return;
    setSyncError(null);
    setNotice(null);
    setConfigError(null);
    setConfigNotice(null);

    if (next) {
      setPanelOn(true);
      if (data?.configured) {
        if (data.source === 'ui' && !data.enabled) {
          setTogglingEmail(true);
          try {
            const cfg = await api.ingestConfig();
            const parsedPort = cfg.port ?? 993;
            const parsedInterval = cfg.poll_interval_minutes ?? 15;
            const parsedLookback = cfg.lookback_days ?? 7;
            const updated = await api.saveIngestConfig({
              enabled: true,
              host: cfg.host ?? '',
              port: parsedPort,
              username: cfg.username ?? '',
              password: null,
              folder: cfg.folder || 'INBOX',
              poll_interval_minutes: parsedInterval,
              lookback_days: parsedLookback,
              sender_allowlist: cfg.sender_allowlist ?? null,
            });
            applyConfigToForm(updated);
            reload();
          } catch (err) {
            setSyncError(errorMessage(err));
          } finally {
            setTogglingEmail(false);
          }
        }
      } else {
        setConfigOpen(true);
        await loadImapConfig();
      }
      return;
    }

    // Turning off
    setConfigOpen(false);
    if (data?.source === 'ui' && data?.configured && data?.enabled) {
      setTogglingEmail(true);
      try {
        const cfg = await api.ingestConfig();
        const updated = await api.saveIngestConfig({
          enabled: false,
          host: cfg.host ?? '',
          port: cfg.port ?? 993,
          username: cfg.username ?? '',
          password: null,
          folder: cfg.folder || 'INBOX',
          poll_interval_minutes: cfg.poll_interval_minutes ?? 15,
          lookback_days: cfg.lookback_days ?? 7,
          sender_allowlist: cfg.sender_allowlist ?? null,
        });
        applyConfigToForm(updated);
        setPanelOn(false);
        reload();
      } catch (err) {
        setSyncError(errorMessage(err));
      } finally {
        setTogglingEmail(false);
      }
      return;
    }
    setPanelOn(false);
  }

  async function handleToggleSlm(next: boolean) {
    if (slmToggling || !canSync) return;
    setSlmError(null);
    setSlmNotice(null);

    if (next) {
      setSlmEnabled(true);
      let cfgSource = slmSource;
      let cfgBaseUrl = slmBaseUrl;
      let cfgModel = slmModel;
      let cfgTimeout = slmTimeout;
      let cfgWasEnabled = false;
      if (!slmLoaded) {
        setSlmLoading(true);
        try {
          const cfg = await api.slmConfig();
          applySlmToForm(cfg);
          setSlmEnabled(true);
          setSlmLoaded(true);
          cfgSource = cfg.source ?? 'none';
          cfgBaseUrl = cfg.base_url ?? '';
          cfgModel = cfg.model || 'qwen2.5:1.5b';
          cfgTimeout = String(cfg.timeout_seconds ?? 15);
          cfgWasEnabled = Boolean(cfg.enabled);
          if (!cfgBaseUrl.trim() || !cfgModel.trim()) {
            setSlmOpen(true);
            return;
          }
        } catch (err) {
          setSlmError(errorMessage(err));
          setSlmOpen(true);
          return;
        } finally {
          setSlmLoading(false);
        }
      } else if (!cfgBaseUrl.trim() || !cfgModel.trim() || cfgSource === 'none') {
        setSlmOpen(true);
        return;
      }

      if (cfgSource === 'ui' && !cfgWasEnabled && cfgBaseUrl.trim() && cfgModel.trim()) {
        setSlmToggling(true);
        try {
          const parsedTimeout = Number.parseFloat(cfgTimeout);
          const updated = await api.saveSlmConfig({
            enabled: true,
            base_url: cfgBaseUrl.trim(),
            model: cfgModel.trim(),
            api_key: null,
            timeout_seconds: Number.isFinite(parsedTimeout) ? parsedTimeout : 15,
          });
          applySlmToForm(updated);
        } catch (err) {
          setSlmError(errorMessage(err));
          setSlmEnabled(false);
        } finally {
          setSlmToggling(false);
        }
      }
      return;
    }

    // Turning off
    setSlmOpen(false);
    setSlmHealth({ kind: 'idle' });
    if (slmSource === 'ui') {
      setSlmToggling(true);
      try {
        const parsedTimeout = Number.parseFloat(slmTimeout);
        const updated = await api.saveSlmConfig({
          enabled: false,
          base_url: slmBaseUrl.trim(),
          model: slmModel.trim() || 'qwen2.5:1.5b',
          api_key: null,
          timeout_seconds: Number.isFinite(parsedTimeout) ? parsedTimeout : 15,
        });
        applySlmToForm(updated);
      } catch (err) {
        setSlmError(errorMessage(err));
      } finally {
        setSlmToggling(false);
      }
      return;
    }
    setSlmEnabled(false);
  }

  async function openSlmEditor() {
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
      setSlmLoaded(true);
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
        const latencyMs = result.latency_ms ?? 0;
        setSlmHealth({ kind: 'ok', latencyMs });
        const s = result.sample_parsed;
        const rupees = (s.amount_paise / 100).toFixed(2);
        setSlmNotice(
          `Model test succeeded in ${latencyMs} ms. Parsed ${s.direction} of Rs. ${rupees} at ${s.merchant}.`,
        );
      } else {
        const msg = result.error || 'Model test failed.';
        setSlmHealth({ kind: 'error', error: msg });
        setSlmError(msg);
      }
    } catch (err) {
      const msg = errorMessage(err);
      setSlmHealth({ kind: 'error', error: msg });
      setSlmError(msg);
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
      setSlmHealth({ kind: 'idle' });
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
      setSlmHealth({ kind: 'idle' });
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

  function applyPreset(preset: ProviderPreset) {
    setHost(preset.host);
    setPort(String(preset.port));
    setConfigError(null);
  }

  useEffect(() => {
    const active = syncing || Boolean(data?.sync_in_progress);
    if (!active) {
      setSyncProgress(null);
      return;
    }
    let cancelled = false;
    const pollStatus = () => {
      void api
        .ingestStatus()
        .then((status) => {
          if (cancelled) return;
          setSyncProgress(status);
        })
        .catch(() => {
          // Ignore transient status poll errors while sync runs.
        });
    };
    pollStatus();
    const timer = window.setInterval(pollStatus, 1200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [syncing, data?.sync_in_progress]);

  async function handleSyncNow() {
    if (syncing || !canSync || !data?.configured) return;
    setSyncing(true);
    setSyncError(null);
    setNotice(null);
    setSyncProgress(null);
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
      setSyncProgress(null);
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
      setPanelOn(Boolean(updated.enabled));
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
  const slmActiveSource = sourceLabel(slmSource);
  const slmBadge = slmStatusBadge({
    enabled: slmEnabled,
    baseUrl: slmBaseUrl,
    model: slmModel,
    health: slmHealth,
  });

  return (
    <section className="section" id="email-ingest" aria-labelledby="email-ingest-heading">
      {loading && <Loading label="Loading email ingest status..." />}
      {!loading && error && (
        <div className="settings-integ-card">
          <div className="settings-integ-head">
            <div className="settings-integ-head-main">
              <div className="settings-integ-title-row">
                <h3 className="settings-integ-title" id="email-ingest-heading">
                  Email ingest
                </h3>
                <span className="status-pill status-overdue">Error</span>
              </div>
              <p className="settings-integ-desc">
                Read-only IMAP polling for Indian bank and UPI alerts. OTP and PIN emails are
                dropped in memory.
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
                <h3 className="settings-integ-title" id="email-ingest-heading">
                  Email ingest
                </h3>
                <span className={emailStatusBadge(data, panelOn).className}>
                  {emailStatusBadge(data, panelOn).label}
                </span>
                {activeSource && <span className="tag">{activeSource}</span>}
              </div>
              <p className="settings-integ-desc">
                Read-only IMAP polling for Indian bank and UPI alerts. Messages are never altered
                and OTP or PIN emails are dropped in memory.
              </p>
            </div>

            {canSync && (
              <div className="settings-integ-head-controls">
                {!data.configured && !configOpen && (
                  <button
                    type="button"
                    className="btn-outline btn-sm"
                    onClick={openConfigEditor}
                  >
                    Configure email ingest
                  </button>
                )}
                <label className={`wt-switch${togglingEmail ? ' is-disabled' : ''}`}>
                  <input
                    type="checkbox"
                    className="wt-switch-input"
                    aria-label="Enable email ingest"
                    checked={panelOn}
                    disabled={togglingEmail}
                    onChange={(e) => void handleToggleEmail(e.target.checked)}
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
                {data.configured && (
                  <dl className="settings-integ-summary-grid">
                    <div className="settings-integ-summary-item">
                      <dt>IMAP folder</dt>
                      <dd>{data.folder}</dd>
                    </div>
                    <div className="settings-integ-summary-item">
                      <dt>Poll interval</dt>
                      <dd className="fig">Every {data.poll_interval_minutes} min</dd>
                    </div>
                    <div className="settings-integ-summary-item">
                      <dt>Pending review</dt>
                      <dd className="fig">{data.pending_count} item(s)</dd>
                    </div>
                    <div className="settings-integ-summary-item">
                      <dt>Last sync</dt>
                      <dd className="fig">
                        {data.last_poll_at ? formatDateTime(data.last_poll_at) : 'Never'}
                      </dd>
                    </div>
                    <div className="settings-integ-summary-item">
                      <dt>Last imported</dt>
                      <dd className="fig">{data.last_imported_count} transaction(s)</dd>
                    </div>
                  </dl>
                )}

                {data.last_status === 'error' && data.last_error && (
                  <ErrorNote message={`Last sync failed: ${data.last_error}`} />
                )}

                {syncError && <ErrorNote message={syncError} />}
                {notice && <Notice>{notice}</Notice>}

                {(syncing || data.sync_in_progress) && (
                  <div
                    role="status"
                    aria-live="polite"
                    style={{
                      display: 'grid',
                      gap: '0.35rem',
                      padding: '0.6rem 0.75rem',
                      borderRadius: 'var(--radius-sm, 8px)',
                      border: '1px solid var(--border)',
                      background: 'var(--bg-subtle, var(--surface))',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: '0.75rem',
                        fontSize: '0.84rem',
                        flexWrap: 'wrap',
                      }}
                    >
                      <span>
                        {syncProgress?.sync_detail ||
                          data.sync_detail ||
                          'Connecting to mail server...'}
                      </span>
                      {(syncProgress?.sync_total ?? 0) > 0 && (
                        <span className="muted fig">
                          {syncProgress?.sync_processed ?? 0}/{syncProgress?.sync_total} ·{' '}
                          {syncProgress?.sync_imported ?? 0} added ·{' '}
                          {syncProgress?.sync_duplicates ?? 0} dup ·{' '}
                          {syncProgress?.sync_dropped ?? 0} skipped
                        </span>
                      )}
                    </div>
                    <div
                      style={{
                        height: '4px',
                        borderRadius: '999px',
                        background: 'var(--line, var(--border))',
                        overflow: 'hidden',
                      }}
                    >
                      <div
                        style={{
                          height: '100%',
                          width: `${
                            (syncProgress?.sync_total ?? 0) > 0
                              ? Math.min(
                                  100,
                                  Math.round(
                                    ((syncProgress?.sync_processed ?? 0) /
                                      Math.max(1, syncProgress?.sync_total ?? 1)) *
                                      100,
                                  ),
                                )
                              : 12
                          }%`,
                          background: 'var(--accent)',
                          transition: 'width 200ms ease',
                        }}
                      />
                    </div>
                  </div>
                )}

                {canSync && (
                  <div className="settings-integ-toolbar">
                    {data.configured && (
                      <button
                        type="button"
                        className="btn"
                        onClick={handleSyncNow}
                        disabled={syncing}
                      >
                        {syncing ? 'Syncing...' : 'Sync now'}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn-outline"
                      onClick={() => (configOpen ? setConfigOpen(false) : void openConfigEditor())}
                      aria-expanded={configOpen}
                    >
                      {configOpen ? 'Hide settings' : 'Edit settings'}
                    </button>
                  </div>
                )}
              </div>

              {canSync && configOpen && (
                <div className="settings-integ-editor">
                  <div className="settings-integ-editor-head">
                    <h4 className="settings-integ-editor-title">IMAP connection settings</h4>
                    <span className="tag">Read-only</span>
                  </div>

                  {configLoading && <Loading label="Loading IMAP configuration..." />}
                  {!configLoading && (
                    <form className="form" onSubmit={handleSaveConfig} noValidate>
                      <div className="settings-integ-presets">
                        <span className="settings-integ-presets-label">Provider preset</span>
                        <div className="pills" role="group" aria-label="IMAP provider presets">
                          {PROVIDER_PRESETS.map((preset) => {
                            const active = Boolean(preset.host && host === preset.host);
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
                          <span className="field-label">IMAP host</span>
                          <input
                            className="input"
                            type="text"
                            value={host}
                            onChange={(e) => setHost(e.target.value)}
                            placeholder="imap.gmail.com"
                            required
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
                          />
                        </label>
                      </div>

                      <p className="hint" style={{ margin: 0 }}>
                        Use a read-only App Password (Gmail, Fastmail, or Outlook). You can also
                        push SMS alerts to <code>POST /api/v1/ingest/message</code>.
                      </p>

                      {configError && <ErrorNote message={configError} />}
                      {configNotice && <Notice>{configNotice}</Notice>}

                      <div className="settings-integ-actions">
                        <div className="settings-integ-actions-primary">
                          <button type="submit" className="btn" disabled={saving}>
                            {saving ? 'Saving...' : 'Save settings'}
                          </button>
                          <button
                            type="button"
                            className="btn-outline"
                            onClick={handleTestConnection}
                            disabled={testing}
                          >
                            {testing ? 'Testing...' : 'Test connection'}
                          </button>
                          <button
                            type="button"
                            className="btn-quiet"
                            onClick={() => setConfigOpen(false)}
                          >
                            Cancel
                          </button>
                        </div>
                        {configSource === 'ui' && (
                          <button
                            type="button"
                            className="btn-link settings-integ-clear"
                            onClick={handleClearConfig}
                            disabled={clearing}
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

      {canSync && (
        <div className="settings-integ-card settings-integ-slm-card" id="slm-parser">
                  <div className="settings-integ-head">
                    <div className="settings-integ-head-main">
                      <div className="settings-integ-title-row">
                        <h4 className="settings-integ-title">Local SLM parser</h4>
                        <span className={slmBadge.className}>{slmBadge.label}</span>
                        {slmActiveSource && <span className="tag">{slmActiveSource}</span>}
                      </div>
                      <p className="settings-integ-desc">
                        Optional fallback for unusual bank formats using Ollama or an
                        OpenAI-compatible endpoint. OTP and security alerts never leave memory.
                      </p>
                    </div>

                    <div className="settings-integ-head-controls">
                      <label className={`wt-switch${slmToggling ? ' is-disabled' : ''}`}>
                        <input
                          type="checkbox"
                          className="wt-switch-input"
                          aria-label="Enable local SLM parser"
                          checked={slmEnabled}
                          disabled={slmToggling}
                          onChange={(e) => void handleToggleSlm(e.target.checked)}
                        />
                        <span className="wt-switch-track" aria-hidden="true">
                          <span className="wt-switch-thumb" />
                        </span>
                        <span className="wt-switch-label">{slmEnabled ? 'On' : 'Off'}</span>
                      </label>
                    </div>
                  </div>

                  {slmEnabled && (
                    <>
                      <div className="settings-integ-body">
                        <dl className="settings-integ-summary-grid">
                          <div className="settings-integ-summary-item">
                            <dt>Endpoint</dt>
                            <dd>{slmBaseUrl || 'Not set'}</dd>
                          </div>
                          <div className="settings-integ-summary-item">
                            <dt>Model</dt>
                            <dd>{slmModel || 'Not set'}</dd>
                          </div>
                          <div className="settings-integ-summary-item">
                            <dt>Timeout</dt>
                            <dd className="fig">{slmTimeout} s</dd>
                          </div>
                          <div className="settings-integ-summary-item">
                            <dt>Health check</dt>
                            <dd className="fig">
                              {slmHealth.kind === 'ok'
                                ? `OK (${slmHealth.latencyMs} ms)`
                                : slmHealth.kind === 'error'
                                  ? 'Failed'
                                  : 'Not tested yet'}
                            </dd>
                          </div>
                        </dl>

                        {slmHealth.kind === 'error' && !slmOpen && (
                          <ErrorNote message={`Model health check failed: ${slmHealth.error}`} />
                        )}

                        {slmNotice && !slmOpen && <Notice>{slmNotice}</Notice>}

                        <div className="settings-integ-toolbar">
                          <button
                            type="button"
                            className="btn-outline"
                            onClick={handleTestSlm}
                            disabled={slmTesting}
                          >
                            {slmTesting ? 'Testing...' : 'Test model'}
                          </button>
                          <button
                            type="button"
                            className="btn-outline"
                            onClick={() => void openSlmEditor()}
                            aria-expanded={slmOpen}
                          >
                            {slmOpen ? 'Hide settings' : 'Edit settings'}
                          </button>
                        </div>
                      </div>

                      {slmOpen && (
                        <div className="settings-integ-editor">
                          <div className="settings-integ-editor-head">
                            <h5 className="settings-integ-editor-title">SLM endpoint settings</h5>
                            <span className="tag">Fallback parser</span>
                          </div>

                          {slmLoading && <Loading label="Loading SLM configuration..." />}
                          {!slmLoading && (
                            <form className="form" onSubmit={handleSaveSlm} noValidate>
                              <div className="settings-integ-presets">
                                <span className="settings-integ-presets-label">
                                  Endpoint preset
                                </span>
                                <div className="pills" role="group" aria-label="SLM endpoint presets">
                                  {SLM_PRESETS.map((preset) => {
                                    const active = Boolean(
                                      preset.baseUrl && slmBaseUrl === preset.baseUrl,
                                    );
                                    return (
                                      <button
                                        key={preset.id}
                                        type="button"
                                        className={`pill${active ? ' current' : ''}`}
                                        aria-pressed={active}
                                        onClick={() => {
                                          setSlmBaseUrl(preset.baseUrl);
                                          setSlmHealth({ kind: 'idle' });
                                          setSlmError(null);
                                        }}
                                      >
                                        {preset.label}
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>

                              <div className="form-grid">
                                <label className="field">
                                  <span className="field-label">Base URL</span>
                                  <input
                                    className="input"
                                    type="url"
                                    value={slmBaseUrl}
                                    onChange={(e) => {
                                      setSlmBaseUrl(e.target.value);
                                      setSlmHealth({ kind: 'idle' });
                                    }}
                                    placeholder="http://ollama:11434/v1"
                                    required
                                  />
                                </label>
                                <label className="field">
                                  <span className="field-label">Model</span>
                                  <input
                                    className="input"
                                    type="text"
                                    value={slmModel}
                                    onChange={(e) => {
                                      setSlmModel(e.target.value);
                                      setSlmHealth({ kind: 'idle' });
                                    }}
                                    placeholder="qwen2.5:1.5b"
                                    required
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
                                      slmHasApiKey
                                        ? 'Saved (leave blank to keep)'
                                        : 'Optional bearer token'
                                    }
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
                                  />
                                </label>
                              </div>

                              {slmError && <ErrorNote message={slmError} />}
                              {slmNotice && <Notice>{slmNotice}</Notice>}

                              <div className="settings-integ-actions">
                                <div className="settings-integ-actions-primary">
                                  <button type="submit" className="btn" disabled={slmSaving}>
                                    {slmSaving ? 'Saving...' : 'Save SLM settings'}
                                  </button>
                                  <button
                                    type="button"
                                    className="btn-outline"
                                    onClick={handleTestSlm}
                                    disabled={slmTesting}
                                  >
                                    {slmTesting ? 'Testing...' : 'Test model'}
                                  </button>
                                  <button
                                    type="button"
                                    className="btn-quiet"
                                    onClick={() => setSlmOpen(false)}
                                  >
                                    Cancel
                                  </button>
                                </div>
                                {slmSource === 'ui' && (
                                  <button
                                    type="button"
                                    className="btn-link settings-integ-clear"
                                    onClick={handleClearSlm}
                                    disabled={slmClearing}
                                  >
                                    {slmClearing ? 'Clearing...' : 'Clear'}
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
