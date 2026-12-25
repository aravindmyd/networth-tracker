import {
  useCallback,
  useEffect,
  useState,
  type FormEvent,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type Income,
  type MetalRateKey,
  type MetalRates,
  type MetalOverrideInput,
  type Owner,
} from '../api';
import { useAuth } from '../auth';
import {
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import {
  currentMonthKolkata,
  formatDate,
  formatMonth,
  formatRateValue,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import { roleLabel } from '../labels';
import { useApi } from '../useApi';

const METAL_FIELDS: { key: MetalRateKey; label: string }[] = [
  { key: 'gold24k_per_gram', label: 'Gold 24k' },
  { key: 'gold22k_per_gram', label: 'Gold 22k' },
  { key: 'gold18k_per_gram', label: 'Gold 18k' },
  { key: 'silver999_per_gram', label: 'Silver 999' },
];

type MetalValues = Record<MetalRateKey, string>;

function metalToValues(rate: MetalRates | null): MetalValues {
  const value = (input: number | null | undefined) =>
    input === null || input === undefined ? '' : String(input);
  return {
    gold24k_per_gram: value(rate?.gold24k_per_gram),
    gold22k_per_gram: value(rate?.gold22k_per_gram),
    gold18k_per_gram: value(rate?.gold18k_per_gram),
    silver999_per_gram: value(rate?.silver999_per_gram),
  };
}

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  useEffect(() => {
    if (location.hash === '#agent') {
      document.getElementById('agent')?.scrollIntoView({ block: 'start' });
    }
  }, [location.hash]);

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError(null);
    try {
      await logout();
      navigate('/login', { replace: true });
    } catch (err) {
      setLogoutError(errorMessage(err));
      setLoggingOut(false);
    }
  }

  return (
    <div className="page settings-page">
      <PageHead title="Settings" />

      <section className="section section-flush">
        <h2 className="serif">Household</h2>
        <dl className="kv settings-kv">
          <div className="kv-row">
            <dt className="muted">Name</dt>
            <dd>{user?.name ?? '—'}</dd>
          </div>
          <div className="kv-row">
            <dt className="muted">Email</dt>
            <dd>{user?.email ?? '—'}</dd>
          </div>
          <div className="kv-row">
            <dt className="muted">Role</dt>
            <dd>{roleLabel(user?.role)}</dd>
          </div>
          <div className="kv-row">
            <dt className="muted">Household ID</dt>
            <dd className="fig num">{user?.household_id ?? '—'}</dd>
          </div>
        </dl>
      </section>

      <OwnersSection />
      <IncomeSection />
      <MetalRatesSection />

      <section className="section" id="agent">
        <h2 className="serif">Agent access</h2>
        <p className="section-intro muted">
          Connect an AI agent to read this ledger and record entries through the Model Context
          Protocol (MCP). The endpoint speaks Streamable HTTP.
        </p>
        <dl className="kv settings-kv">
          <div className="kv-row">
            <dt className="muted">MCP endpoint</dt>
            <dd className="fig break">{window.location.origin}/mcp</dd>
          </div>
          <div className="kv-row">
            <dt className="muted">Transport</dt>
            <dd>Streamable HTTP</dd>
          </div>
          <div className="kv-row">
            <dt className="muted">Authentication</dt>
            <dd>
              OAuth 2.1 <span className="tag tag-gap">Coming soon</span>
            </dd>
          </div>
        </dl>
        <p className="section-intro muted agent-note">
          OAuth and agent tokens are not available yet. Once they are, you will create, name and
          revoke agent access here. Entries written by an agent will show a marker like{' '}
          <span className="agent">Claude, agent</span> in the activity feed.
        </p>
      </section>

      <section className="section session-section">
        <h2 className="serif">Session</h2>
        <p className="section-intro muted">
          Signed in as {user?.email}. Signing out ends this session on this device.
        </p>
        <div className="form-actions">
          <button type="button" className="btn-quiet" onClick={handleLogout} disabled={loggingOut}>
            {loggingOut ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
        {logoutError && <ErrorNote message={logoutError} />}
      </section>
    </div>
  );
}

function OwnersSection() {
  const { data: owners, loading, error, reload } = useApi(() => api.listOwners(), []);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const activeCount = (owners ?? []).filter((owner) => owner.active).length;

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('Enter a name for the family member.');
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const created = await api.createOwner(trimmed);
      setName('');
      setNotice(`${created.name} added. You can now assign assets and loans to ${created.name}.`);
      reload();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function toggle(owner: Owner) {
    if (rowBusy !== null) return;
    setNotice(null);
    setFormError(null);
    setRowBusy(owner.id);
    try {
      const updated = await api.updateOwner(owner.id, { active: !owner.active });
      setNotice(
        updated.active
          ? `${updated.name} reactivated.`
          : `${updated.name} deactivated. Their name stays on past records.`,
      );
      reload();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  return (
    <section className="section">
      <h2 className="serif">Family members</h2>
      <p className="section-intro muted">
        Owners are the people (or “Joint”) you can assign assets and loans to. Active owners appear
        as tabs on the dashboard. Separate sign-in accounts for family members are not available
        yet.
      </p>
      {loading ? (
        <Loading label="Loading family members…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <>
          <div className="ledger owners-list">
            {(owners ?? []).map((owner) => (
              <div
                key={owner.id}
                className="row"
                style={{ gridTemplateColumns: 'minmax(0,1fr) auto auto', alignItems: 'center' }}
              >
                <span>{owner.name}</span>
                <span className="tag">{owner.active ? 'Active' : 'Inactive'}</span>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => void toggle(owner)}
                  disabled={rowBusy === owner.id || (owner.active && activeCount <= 1)}
                  title={
                    owner.active && activeCount <= 1 ? 'At least one active owner is needed' : undefined
                  }
                >
                  {rowBusy === owner.id ? 'Saving…' : owner.active ? 'Deactivate' : 'Reactivate'}
                </button>
              </div>
            ))}
          </div>
          <form className="form settings-form" onSubmit={handleAdd} noValidate>
            <Field
              label="Add family member"
              htmlFor="owner-name"
              hint="For example a spouse, parent, or Joint for shared ownership."
            >
              <input
                id="owner-name"
                className="input"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Family member"
                autoComplete="off"
              />
            </Field>
            {formError && <ErrorNote message={formError} />}
            {notice && <Notice>{notice}</Notice>}
            <div className="form-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Adding…' : 'Add family member'}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  );
}

function IncomeSection() {
  const { data: latest, loading, error, reload } = useApi<Income | null>(async () => {
    try {
      return await api.latestIncome();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }, []);

  return (
    <section className="section">
      <h2 className="serif">Monthly income</h2>
      <p className="section-intro muted">
        Take-home pay is used only to show the EMI ratio and monthly surplus on the dashboard.
      </p>
      {loading ? (
        <Loading label="Loading income…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <IncomeForm latest={latest} />
      )}
    </section>
  );
}

function IncomeForm({ latest }: { latest: Income | null }) {
  const month = currentMonthKolkata();
  const [value, setValue] = useState(latest ? paiseToRupeesInput(latest.take_home_paise) : '');
  const [last, setLast] = useState<Income | null>(latest);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const hint = last
    ? last.month === month
      ? `Saving updates ${formatMonth(month)}.`
      : `Last recorded for ${formatMonth(last.month)}. Saving stores this for ${formatMonth(month)}.`
    : `No income recorded yet. Saving stores it for ${formatMonth(month)}.`;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    const paise = rupeesToPaise(value);
    if (paise === null || paise < 0) {
      setError('Enter your monthly take-home income in rupees, for example 238434.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const saved = await api.putIncome(month, paise);
      setLast(saved);
      setValue(paiseToRupeesInput(saved.take_home_paise));
      setNotice(`Take-home income saved for ${formatMonth(saved.month)}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form settings-form" onSubmit={handleSubmit} noValidate>
      <Field label="Take-home income (₹)" htmlFor="income-amount" hint={hint}>
        <input
          id="income-amount"
          className="input fig"
          type="text"
          inputMode="decimal"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder="e.g. 238434"
          autoComplete="off"
        />
      </Field>
      {error && <ErrorNote message={error} />}
      {notice && <Notice>{notice}</Notice>}
      <div className="form-actions">
        <button type="submit" className="btn" disabled={busy}>
          {busy ? 'Saving income…' : 'Save income'}
        </button>
      </div>
    </form>
  );
}

function MetalRatesSection() {
  const [latest, setLatest] = useState<MetalRates | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [values, setValues] = useState<MetalValues>(() => metalToValues(null));
  const [notice, setNotice] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadLatest = useCallback(async (showSpinner: boolean) => {
    if (showSpinner) setInitialLoading(true);
    setLoadError(null);
    try {
      const rate = await api.latestMetalRates();
      setLatest(rate);
      setValues(metalToValues(rate));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setLatest(null);
        setValues(metalToValues(null));
      } else if (!(err instanceof ApiError && err.status === 401)) {
        setLoadError(errorMessage(err));
      }
    } finally {
      if (showSpinner) setInitialLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLatest(true);
  }, [loadLatest]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    setFormError(null);
    const payload: MetalOverrideInput = {};
    for (const field of METAL_FIELDS) {
      const raw = values[field.key].trim().replace(/,/g, '');
      if (raw === '') continue;
      if (!/^\d+(\.\d+)?$/.test(raw) || Number(raw) <= 0) {
        setFormError(
          `Enter ${field.label.toLowerCase()} as a positive number in rupees, for example 7245.50.`,
        );
        return;
      }
      payload[field.key] = raw;
    }
    if (Object.keys(payload).length === 0) {
      setFormError('Enter at least one rate to save an override.');
      return;
    }
    setBusy(true);
    try {
      await api.setMetalOverride(payload);
      await loadLatest(false);
      setNotice('Metal rates saved as a manual override.');
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section">
      <h2 className="serif">Metal rates</h2>
      <p className="section-intro muted">
        Latest rates per gram in rupees, used for gold and silver values. A manual override is
        saved as a new rate entry.
      </p>

      {initialLoading ? (
        <Loading label="Loading metal rates…" />
      ) : (
        <>
          {loadError && <ErrorBlock message={loadError} onRetry={() => void loadLatest(true)} />}

          <div className="metal-latest">
            {latest ? (
              <>
                <dl className="kv settings-kv">
                  {METAL_FIELDS.map((field) => (
                    <div className="kv-row" key={field.key}>
                      <dt className="muted">{field.label}</dt>
                      <dd>
                        <span className="fig">{formatRateValue(latest[field.key])}</span>{' '}
                        <span className="muted small">per gram</span>
                      </dd>
                    </div>
                  ))}
                </dl>
                <p className="muted small metal-meta">
                  Source: {latest.source || 'Unknown'}
                  {latest.override ? ', manual override' : ''}. Retrieved{' '}
                  {formatDate(latest.fetched_at)}.
                </p>
              </>
            ) : (
              <p className="muted metal-empty">
                No metal rates recorded yet. Save a manual override below to set them.
              </p>
            )}
          </div>

          <form className="form metal-form" onSubmit={handleSubmit} noValidate>
            <h3 className="serif form-subhead">Manual override</h3>
            <p className="hint form-hint">
              Enter rates in rupees per gram. Leave a field blank to clear that rate. At least one
              rate is needed.
            </p>
            <div className="form-grid">
              {METAL_FIELDS.map((field) => (
                <Field
                  key={field.key}
                  label={`${field.label} (₹ per gram)`}
                  htmlFor={`metal-${field.key}`}
                >
                  <input
                    id={`metal-${field.key}`}
                    className="input fig"
                    type="text"
                    inputMode="decimal"
                    value={values[field.key]}
                    onChange={(event) =>
                      setValues((previous) => ({ ...previous, [field.key]: event.target.value }))
                    }
                    placeholder="e.g. 7245.50"
                    autoComplete="off"
                  />
                </Field>
              ))}
            </div>
            {formError && <ErrorNote message={formError} />}
            {notice && <Notice>{notice}</Notice>}
            <div className="form-actions">
              <button type="submit" className="btn-quiet" disabled={busy}>
                {busy ? 'Saving rates…' : 'Save metal rates'}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  );
}
