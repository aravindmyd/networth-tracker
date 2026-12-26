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
  type CustomView,
  type Income,
  type MetalRateKey,
  type MetalRates,
  type MetalOverrideInput,
  type Owner,
} from '../api';
import { useAuth } from '../auth';
import { ImportExportSection } from '../components/ImportExport';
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
  formatInr,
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
    if (!location.hash) return;
    document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: 'start' });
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
      <CustomViewsSection />
      <IncomeSection />
      <MetalRatesSection />
      <ImportExportSection />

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

      <ChangePasswordSection />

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

function ChangePasswordSection() {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);
    if (!currentPassword) {
      setError('Enter your current password.');
      return;
    }
    if (newPassword.length < 12) {
      setError('Use at least 12 characters for the new password.');
      return;
    }
    if (newPassword.length > 128) {
      setError('Use at most 128 characters for the new password.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('The new password and confirmation do not match.');
      return;
    }
    if (newPassword === currentPassword) {
      setError('The new password must be different from the current password.');
      return;
    }
    setBusy(true);
    try {
      await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setNotice('Password changed. Other signed-in sessions have been signed out.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section" id="change-password">
      <h2 className="serif">Change password</h2>
      <p className="section-intro muted">
        Use at least 12 characters and avoid your name or email. Changing your password signs out
        all other sessions; this device stays signed in.
      </p>
      <form className="form settings-form" onSubmit={handleSubmit} noValidate>
        <Field label="Current password" htmlFor="current-password">
          <input
            id="current-password"
            className="input"
            type="password"
            autoComplete="current-password"
            maxLength={128}
            value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)}
          />
        </Field>
        <Field
          label="New password"
          htmlFor="new-password"
          hint="At least 12 characters."
        >
          <input
            id="new-password"
            className="input"
            type="password"
            autoComplete="new-password"
            maxLength={128}
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
          />
        </Field>
        <Field label="Confirm new password" htmlFor="confirm-password">
          <input
            id="confirm-password"
            className="input"
            type="password"
            autoComplete="new-password"
            maxLength={128}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
          />
        </Field>
        {error && <ErrorNote message={error} />}
        {notice && <Notice>{notice}</Notice>}
        <div className="form-actions">
          <button type="submit" className="btn-quiet" disabled={busy}>
            {busy ? 'Changing…' : 'Change password'}
          </button>
        </div>
      </form>
    </section>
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
      window.dispatchEvent(new Event('wt:owners-changed'));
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
      window.dispatchEvent(new Event('wt:owners-changed'));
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
        Owners are the people (or “Joint”) you can assign assets, loans, insurance policies and
        income to. Active owners appear in the global Household / member selector shown above
        every page; group a few members in Custom views below for a combined view. Separate
        sign-in accounts for family members are not available yet.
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

function CustomViewsSection() {
  const { data, loading, error, reload } = useApi<{ owners: Owner[]; views: CustomView[] }>(
    async () => {
      const [owners, views] = await Promise.all([api.listOwners(), api.listViews()]);
      return { owners, views };
    },
    [],
  );
  const [name, setName] = useState('');
  const [members, setMembers] = useState<string[]>([]);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rowBusy, setRowBusy] = useState<number | null>(null);

  const owners = data?.owners ?? [];
  const views = data?.views ?? [];
  const selectableOwners = owners.filter((owner) => owner.active || members.includes(owner.name));
  const confirmView = views.find((view) => view.id === confirmId) ?? null;

  useEffect(() => {
    const onChange = () => reload();
    window.addEventListener('wt:owners-changed', onChange);
    return () => window.removeEventListener('wt:owners-changed', onChange);
  }, [reload]);

  function resetForm() {
    setName('');
    setMembers([]);
    setEditingId(null);
    setFormError(null);
  }

  function startEdit(view: CustomView) {
    setNotice(null);
    setRowError(null);
    setConfirmId(null);
    setEditingId(view.id);
    setName(view.name);
    setMembers([...view.members]);
    setFormError(null);
  }

  function toggleMember(memberName: string) {
    setMembers((previous) =>
      previous.includes(memberName)
        ? previous.filter((item) => item !== memberName)
        : [...previous, memberName],
    );
    setFormError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    setRowError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('Enter a name for the view.');
      return;
    }
    if (members.length === 0) {
      setFormError('Choose at least one family member for this view.');
      return;
    }
    // Keep owner order for a predictable member list.
    const orderedMembers = owners
      .map((owner) => owner.name)
      .filter((ownerName) => members.includes(ownerName));
    setBusy(true);
    setFormError(null);
    try {
      if (editingId !== null) {
        const updated = await api.updateView(editingId, {
          name: trimmed,
          members: orderedMembers,
        });
        setNotice(`View "${updated.name}" updated.`);
      } else {
        const created = await api.createView({ name: trimmed, members: orderedMembers });
        setNotice(`View "${created.name}" added. Pick it in the Viewing bar above.`);
      }
      resetForm();
      reload();
      window.dispatchEvent(new Event('wt:views-changed'));
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function removeView(view: CustomView) {
    if (rowBusy !== null) return;
    setRowBusy(view.id);
    setRowError(null);
    setNotice(null);
    try {
      await api.deleteView(view.id);
      setConfirmId(null);
      if (editingId === view.id) resetForm();
      setNotice(`View "${view.name}" removed.`);
      reload();
      window.dispatchEvent(new Event('wt:views-changed'));
    } catch (err) {
      setRowError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  return (
    <section className="section" id="views">
      <h2 className="serif">Custom views</h2>
      <p className="section-intro muted">
        Save a group of family members — for example you and your spouse — and pick it in the
        Viewing bar above every page to see their combined net worth, assets, loans and insurance.
        A member&apos;s own share and business capital are added together.
      </p>
      {loading ? (
        <Loading label="Loading custom views…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <>
          {views.length === 0 ? (
            <p className="muted">No custom views yet.</p>
          ) : (
            <div className="ledger views-list">
              {views.map((view) => (
                <div
                  key={view.id}
                  className="row"
                  style={{ gridTemplateColumns: 'minmax(0,1fr) auto', alignItems: 'center' }}
                >
                  <div className="row-main">
                    <div className="row-title">{view.name}</div>
                    <div className="row-meta muted">{view.members.join(' + ')}</div>
                  </div>
                  <span style={{ display: 'flex', gap: 14, whiteSpace: 'nowrap' }}>
                    <button type="button" className="lnk-btn" onClick={() => startEdit(view)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="lnk-btn"
                      onClick={() => {
                        setNotice(null);
                        setRowError(null);
                        setConfirmId(view.id);
                        setEditingId(null);
                      }}
                    >
                      Remove
                    </button>
                  </span>
                </div>
              ))}
            </div>
          )}

          {confirmView && (
            <section className="panel">
              <h3 className="serif form-subhead">Remove view &ldquo;{confirmView.name}&rdquo;?</h3>
              <p className="panel-intro">
                This removes the saved view only. Family members and their records are unchanged.
              </p>
              {rowError && <ErrorNote message={rowError} />}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => void removeView(confirmView)}
                  disabled={rowBusy !== null}
                >
                  {rowBusy !== null ? 'Removing…' : 'Remove view'}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => {
                    setConfirmId(null);
                    setRowError(null);
                  }}
                  disabled={rowBusy !== null}
                >
                  Cancel
                </button>
              </div>
            </section>
          )}

          <form className="form settings-form views-form" onSubmit={handleSubmit} noValidate>
            <h3 className="serif form-subhead">
              {editingId !== null ? 'Edit view' : 'Add a view'}
            </h3>
            <Field
              label="View name"
              htmlFor="view-name"
              hint="For example Me + Spouse, Our family, Parents."
            >
              <input
                id="view-name"
                className="input"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Me + Spouse"
                autoComplete="off"
              />
            </Field>
            <fieldset className="view-members">
              <legend className="field-label">Family members</legend>
              <div className="owner-checks">
                {selectableOwners.length === 0 ? (
                  <span className="muted">Add family members above first.</span>
                ) : (
                  selectableOwners.map((owner) => (
                    <label key={owner.id} className="owner-check">
                      <input
                        type="checkbox"
                        checked={members.includes(owner.name)}
                        onChange={() => toggleMember(owner.name)}
                      />
                      <span>{owner.name}</span>
                      {!owner.active && <span className="tag">Inactive</span>}
                    </label>
                  ))
                )}
              </div>
              <p className="hint">
                Pick one or more members. Their ownership shares, business capital, loans and
                policies are combined in this view.
              </p>
            </fieldset>
            {formError && <ErrorNote message={formError} />}
            {notice && <Notice>{notice}</Notice>}
            <div className="form-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Saving…' : editingId !== null ? 'Update view' : 'Add view'}
              </button>
              {editingId !== null && (
                <button type="button" className="btn-quiet" onClick={resetForm} disabled={busy}>
                  Cancel
                </button>
              )}
            </div>
          </form>
        </>
      )}
    </section>
  );
}

function latestByOwner(incomes: Income[]): Record<string, Income> {
  const map: Record<string, Income> = {};
  for (const income of incomes) {
    if (income.owner === null) continue;
    const key = income.owner.toLowerCase();
    if (!(key in map)) map[key] = income;
  }
  return map;
}

function IncomeSection() {
  const { data, loading, error, reload } = useApi<{ owners: Owner[]; incomes: Income[] }>(
    async () => {
      const [owners, incomes] = await Promise.all([api.listOwners(), api.listIncome()]);
      return { owners, incomes };
    },
    [],
  );
  const activeOwners = (data?.owners ?? []).filter((owner) => owner.active);

  useEffect(() => {
    const onChange = () => reload();
    window.addEventListener('wt:owners-changed', onChange);
    return () => window.removeEventListener('wt:owners-changed', onChange);
  }, [reload]);

  return (
    <section className="section">
      <h2 className="serif">Monthly income</h2>
      <p className="section-intro muted">
        Take-home pay for each family member. Household figures sum everyone&apos;s latest month;
        choosing a member in the global selector shows that member&apos;s income and EMI ratio.
      </p>
      {loading ? (
        <Loading label="Loading income…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : activeOwners.length === 0 ? (
        <p className="muted">
          Add a family member above, then set their monthly take-home income here.
        </p>
      ) : (
        <IncomeForm owners={activeOwners} incomes={data?.incomes ?? []} />
      )}
    </section>
  );
}

function IncomeForm({ owners, incomes }: { owners: Owner[]; incomes: Income[] }) {
  const month = currentMonthKolkata();
  const latest = latestByOwner(incomes);
  const [values, setValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const owner of owners) {
      const last = latest[owner.name.toLowerCase()];
      initial[owner.name] = last ? paiseToRupeesInput(last.take_home_paise) : '';
    }
    return initial;
  });
  const [saved, setSaved] = useState<Record<string, Income>>(() => ({ ...latest }));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const totalPaise = owners.reduce((sum, owner) => {
    const raw = (values[owner.name] ?? '').trim();
    if (raw === '') return sum;
    const paise = rupeesToPaise(raw);
    return paise !== null && paise >= 0 ? sum + paise : sum;
  }, 0);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    const entries: { name: string; paise: number }[] = [];
    for (const owner of owners) {
      const raw = (values[owner.name] ?? '').trim();
      if (raw === '') continue;
      const paise = rupeesToPaise(raw);
      if (paise === null || paise < 0) {
        setError(
          `Enter ${owner.name}'s monthly income in rupees, for example 50000, or leave it blank.`,
        );
        return;
      }
      entries.push({ name: owner.name, paise });
    }
    if (entries.length === 0) {
      setError("Enter at least one family member's take-home income.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const nextSaved = { ...saved };
      for (const entry of entries) {
        const result = await api.putIncome(month, entry.paise, entry.name);
        nextSaved[entry.name.toLowerCase()] = result;
      }
      setSaved(nextSaved);
      const names = entries.map((entry) => entry.name).join(', ');
      setNotice(`Take-home income saved for ${formatMonth(month)} (${names}).`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form settings-form" onSubmit={handleSubmit} noValidate>
      <div className="form-grid">
        {owners.map((owner, index) => {
          const last = saved[owner.name.toLowerCase()];
          const hint = last
            ? last.month === month
              ? `Saving updates ${formatMonth(month)}.`
              : `Last recorded for ${formatMonth(last.month)}. Saving stores this for ${formatMonth(month)}.`
            : `No income recorded yet. Saving stores it for ${formatMonth(month)}.`;
          return (
            <Field
              key={owner.id}
              label={`${owner.name} — take-home (₹)`}
              htmlFor={`income-owner-${index}`}
              hint={hint}
            >
              <input
                id={`income-owner-${index}`}
                className="input fig"
                type="text"
                inputMode="decimal"
                value={values[owner.name] ?? ''}
                onChange={(event) =>
                  setValues((previous) => ({ ...previous, [owner.name]: event.target.value }))
                }
                placeholder="e.g. 50000"
                autoComplete="off"
              />
            </Field>
          );
        })}
      </div>
      <p className="hint form-hint">
        <strong>Total monthly take-home: {formatInr(totalPaise)}</strong> for {formatMonth(month)}.
      </p>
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
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNotice, setRefreshNotice] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);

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

  async function refreshLive() {
    if (refreshing) return;
    setRefreshing(true);
    setRefreshNotice(null);
    setRefreshError(null);
    try {
      const rate = await api.refreshMetalRates();
      setLatest(rate);
      setValues(metalToValues(rate));
      setRefreshNotice(
        `Live rates refreshed from ${rate.source ?? 'the provider'}. Gold and silver holdings were revalued.`,
      );
    } catch (err) {
      setRefreshError(errorMessage(err));
    } finally {
      setRefreshing(false);
    }
  }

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
        Latest rates per gram in rupees, used to value gold and silver assets from their grams and
        purity. Live rates default to GoodReturns retail rates for the configured city (indicative,
        excluding GST, TCS and making charges) and refresh automatically every day at 10:00 IST; if
        the spot provider is enabled, international spot × USD/INR is used instead. The source of
        the latest rate is shown below. A manual override is saved as a new rate entry and revalues
        holdings immediately.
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
                No metal rates recorded yet. Refresh live rates or save a manual override below.
              </p>
            )}
          </div>

          <div className="form-actions" style={{ marginTop: 12 }}>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => void refreshLive()}
              disabled={refreshing}
            >
              {refreshing ? 'Refreshing…' : 'Refresh live rates now'}
            </button>
          </div>
          {refreshError && <ErrorNote message={refreshError} />}
          {refreshNotice && <Notice>{refreshNotice}</Notice>}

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
