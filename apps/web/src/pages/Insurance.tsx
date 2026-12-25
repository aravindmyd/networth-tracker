import { useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Policy,
  type PolicyCategory,
  type PolicyCreateInput,
  type PolicyUpdateInput,
  type PremiumFrequency,
} from '../api';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import {
  daysUntil,
  dueLabel,
  formatDate,
  formatInr,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import {
  POLICY_CATEGORIES,
  PREMIUM_FREQUENCIES,
  frequencyLabel,
  policyCategoryLabel,
  statusLabel,
} from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

export default function InsurancePage() {
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const filterName = view ? view.name : owner;
  const [params, setParams] = useSearchParams();
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [editingPolicy, setEditingPolicy] = useState<Policy | null>(null);
  const [confirmPolicyId, setConfirmPolicyId] = useState<number | null>(null);
  const { data: policies, loading, error, reload } = useApi(
    () => api.listPolicies('all', ownerParam, viewParam),
    [ownerParam, viewParam, viewKey],
  );

  const activeCount = policies?.filter((policy) => policy.status === 'active').length ?? 0;
  const confirmPolicy = policies?.find((policy) => policy.id === confirmPolicyId) ?? null;

  // Open the form when the mobile "Add new" sheet sends us here with ?new=1.
  useEffect(() => {
    if (params.get('new') === '1') {
      setShowForm(true);
      setNotice(null);
      setActionError(null);
    }
  }, [params]);

  function clearNewParam() {
    if (!params.has('new')) return;
    const next = new URLSearchParams(params);
    next.delete('new');
    setParams(next, { replace: true });
  }

  function openForm() {
    setNotice(null);
    setActionError(null);
    setEditingPolicy(null);
    setConfirmPolicyId(null);
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function handleCreated(policy: Policy) {
    setShowForm(false);
    clearNewParam();
    setActionError(null);
    setNotice(`${policy.name} added.`);
    reload();
  }

  function handleSaved(policy: Policy) {
    setEditingPolicy(null);
    setActionError(null);
    setNotice(`${policy.name} updated.`);
    reload();
  }

  function startEdit(policy: Policy) {
    setShowForm(false);
    clearNewParam();
    setConfirmPolicyId(null);
    setNotice(null);
    setActionError(null);
    setEditingPolicy(policy);
    window.scrollTo(0, 0);
  }

  async function removePolicy(policy: Policy) {
    if (busyId !== null) return;
    setBusyId(policy.id);
    setNotice(null);
    setActionError(null);
    try {
      await api.removePolicy(policy.id);
      setConfirmPolicyId(null);
      if (editingPolicy?.id === policy.id) setEditingPolicy(null);
      setNotice(`${policy.name} removed.`);
      reload();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function markPaid(policy: Policy) {
    if (busyId !== null || policy.premium_paise <= 0) return;
    setBusyId(policy.id);
    setNotice(null);
    setActionError(null);
    try {
      await api.recordPremium(policy.id, { amount_paise: policy.premium_paise });
      setNotice(`Premium of ${formatInr(policy.premium_paise)} recorded for ${policy.name}.`);
      reload();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="page">
      <PageHead
        title="Insurance"
        sub={
          policies
            ? `${activeCount} active ${activeCount === 1 ? 'policy' : 'policies'}${
                view
                  ? ` · ${view.name} (${view.members.join(' + ')})`
                  : owner
                    ? ` · ${owner}'s policies`
                    : ''
              }`
            : undefined
        }
        actions={
          showForm ? (
            <button type="button" className="btn-quiet" onClick={closeForm}>
              Close form
            </button>
          ) : (
            <button type="button" className="btn" onClick={openForm}>
              Add policy
            </button>
          )
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && <ErrorNote message={actionError} />}

      {confirmPolicy && (
        <section className="panel">
          <h2 className="serif">Remove {confirmPolicy.name}?</h2>
          <p className="panel-intro">
            This permanently deletes the policy and any premium payments recorded for it. It cannot
            be undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void removePolicy(confirmPolicy)}
              disabled={busyId !== null}
            >
              {busyId === confirmPolicy.id ? 'Removing…' : 'Remove policy'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => setConfirmPolicyId(null)}
              disabled={busyId !== null}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {editingPolicy && (
        <EditPolicyForm
          policy={editingPolicy}
          onSaved={handleSaved}
          onCancel={() => setEditingPolicy(null)}
        />
      )}

      {showForm && (
        <AddPolicyForm
          defaultOwner={defaultOwnerName}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      <section className="section section-list">
        {loading ? (
          <Loading label="Loading insurance policies…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : policies && policies.length === 0 ? (
          <EmptyState
            title={filterName ? `No insurance policies for ${filterName}` : 'No insurance policies yet'}
          >
            {filterName
              ? `Add a policy for ${filterName}, or switch the filter to Household to see all policies.`
              : 'Add a policy to keep track of premiums, due dates and who is covered.'}
          </EmptyState>
        ) : policies ? (
          <div className="ledger insurance-ledger">
            <div className="ledger-head policy-cols">
              <span>Policy</span>
              <span>Premium</span>
              <span>Next due</span>
              <span />
            </div>
            {policies.map((policy) => {
              const days = policy.next_due_on ? daysUntil(policy.next_due_on) : null;
              const overdue = days !== null && days < 0;
              const metaParts = [
                policyCategoryLabel(policy.category),
                policy.owner ? `for ${policy.owner}` : null,
                policy.insurer,
                policy.policy_no ? `Policy ${policy.policy_no}` : null,
                policy.covered ? `Covers ${policy.covered}` : null,
              ].filter(Boolean);
              return (
                <div className="row policy-cols" key={policy.id}>
                  <div className="row-main policy-main">
                    <div className="row-title">
                      {policy.name}
                      {policy.status !== 'active' && (
                        <span className="tag tag-gap">{statusLabel(policy.status)}</span>
                      )}
                    </div>
                    <div className="row-meta muted">{metaParts.join(', ')}</div>
                  </div>
                  <div className="policy-premium">
                    <div className="fig">
                      {policy.premium_paise > 0 ? (
                        formatInr(policy.premium_paise)
                      ) : (
                        <span className="muted">Not set</span>
                      )}
                    </div>
                    <div className="muted small">{frequencyLabel(policy.frequency)}</div>
                  </div>
                  <div className="policy-due">
                    {policy.next_due_on ? (
                      <>
                        <div className="fig">{formatDate(policy.next_due_on)}</div>
                        <div className="small">
                          {overdue ? (
                            <span className="tag">{dueLabel(policy.next_due_on)}</span>
                          ) : (
                            <span className="muted">{dueLabel(policy.next_due_on)}</span>
                          )}
                        </div>
                      </>
                    ) : (
                      <span className="muted">Not set</span>
                    )}
                  </div>
                  <div
                    className="policy-action"
                    style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'flex-end', alignItems: 'center' }}
                  >
                    <button
                      type="button"
                      className="btn-quiet"
                      onClick={() => markPaid(policy)}
                      disabled={busyId !== null || policy.premium_paise <= 0}
                      title={
                        policy.premium_paise <= 0
                          ? 'Add a premium amount to record payments.'
                          : undefined
                      }
                    >
                      {busyId === policy.id ? 'Recording…' : 'Mark premium paid'}
                    </button>
                    <button type="button" className="lnk-btn" onClick={() => startEdit(policy)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="lnk-btn"
                      onClick={() => {
                        setShowForm(false);
                        setEditingPolicy(null);
                        setNotice(null);
                        setActionError(null);
                        setConfirmPolicyId(policy.id);
                      }}
                    >
                      Remove
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : null}
      </section>
    </div>
  );
}

function AddPolicyForm({
  defaultOwner,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  onCreated: (policy: Policy) => void;
  onCancel: () => void;
}) {
  const { data: owners } = useApi(() => api.listOwners(), []);
  const [category, setCategory] = useState<PolicyCategory>('life');
  const [name, setName] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [insurer, setInsurer] = useState('');
  const [policyNo, setPolicyNo] = useState('');
  const [covered, setCovered] = useState('');
  const [premium, setPremium] = useState('');
  const [frequency, setFrequency] = useState<PremiumFrequency>('annual');
  const [nextDue, setNextDue] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the policy.');
      return;
    }
    const premiumPaise = rupeesToPaise(premium);
    if (premiumPaise === null || premiumPaise <= 0) {
      setError('Enter the premium amount in rupees, for example 28000.');
      return;
    }
    const body: PolicyCreateInput = {
      name: trimmedName,
      category,
      premium_paise: premiumPaise,
      frequency,
      owner: owner || null,
    };
    if (insurer.trim()) body.insurer = insurer.trim();
    if (policyNo.trim()) body.policy_no = policyNo.trim();
    if (covered.trim()) body.covered = covered.trim();
    if (nextDue) body.next_due_on = nextDue;

    setBusy(true);
    setError(null);
    try {
      const created = await api.createPolicy(body);
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Add policy</h2>
      <p className="panel-intro">
        Keep the premium and next due date in one place. Marking a premium paid advances the next
        due date by the payment frequency.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field label="Category" htmlFor="policy-category">
            <select
              id="policy-category"
              className="input"
              value={category}
              onChange={(event) => setCategory(event.target.value as PolicyCategory)}
            >
              {POLICY_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Policy name" htmlFor="policy-name">
            <input
              id="policy-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Term life cover"
              autoComplete="off"
            />
          </Field>
          <Field
            label="Family member"
            htmlFor="policy-owner"
            hint="Whose policy this is. Filters with the global member selector."
          >
            <select
              id="policy-owner"
              className="input"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Unassigned</option>
              {(owners ?? [])
                .filter((option) => option.active)
                .map((option) => (
                  <option key={option.id} value={option.name}>
                    {option.name}
                  </option>
                ))}
            </select>
          </Field>
          <Field label="Insurer" htmlFor="policy-insurer" hint="Optional.">
            <input
              id="policy-insurer"
              className="input"
              type="text"
              value={insurer}
              onChange={(event) => setInsurer(event.target.value)}
              placeholder="e.g. LIC"
              autoComplete="off"
            />
          </Field>
          <Field label="Policy number" htmlFor="policy-number" hint="Optional.">
            <input
              id="policy-number"
              className="input"
              type="text"
              value={policyNo}
              onChange={(event) => setPolicyNo(event.target.value)}
              placeholder="e.g. 912345678"
              autoComplete="off"
            />
          </Field>
          <Field label="Covered" htmlFor="policy-covered" hint="Optional. Who or what the policy covers.">
            <input
              id="policy-covered"
              className="input"
              type="text"
              value={covered}
              onChange={(event) => setCovered(event.target.value)}
              placeholder="e.g. Aravindh"
              autoComplete="off"
            />
          </Field>
          <Field label="Premium amount (₹)" htmlFor="policy-premium" hint="Used when you mark a premium paid.">
            <input
              id="policy-premium"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={premium}
              onChange={(event) => setPremium(event.target.value)}
              placeholder="e.g. 28000"
              autoComplete="off"
            />
          </Field>
          <Field label="Frequency" htmlFor="policy-frequency">
            <select
              id="policy-frequency"
              className="input"
              value={frequency}
              onChange={(event) => setFrequency(event.target.value as PremiumFrequency)}
            >
              {PREMIUM_FREQUENCIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Next due on" htmlFor="policy-next-due" hint="Optional.">
            <input
              id="policy-next-due"
              className="input"
              type="date"
              value={nextDue}
              onChange={(event) => setNextDue(event.target.value)}
            />
          </Field>
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding policy…' : 'Add policy'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}

function EditPolicyForm({
  policy,
  onSaved,
  onCancel,
}: {
  policy: Policy;
  onSaved: (policy: Policy) => void;
  onCancel: () => void;
}) {
  const { data: owners } = useApi(() => api.listOwners(), []);
  const [category, setCategory] = useState<PolicyCategory>(policy.category as PolicyCategory);
  const [name, setName] = useState(policy.name);
  const [owner, setOwner] = useState(policy.owner ?? '');
  const [insurer, setInsurer] = useState(policy.insurer ?? '');
  const [policyNo, setPolicyNo] = useState(policy.policy_no ?? '');
  const [covered, setCovered] = useState(policy.covered ?? '');
  const [premium, setPremium] = useState(paiseToRupeesInput(policy.premium_paise));
  const [frequency, setFrequency] = useState<PremiumFrequency>(policy.frequency as PremiumFrequency);
  const [nextDue, setNextDue] = useState(policy.next_due_on ?? '');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the policy.');
      return;
    }
    const premiumPaise = rupeesToPaise(premium);
    if (premiumPaise === null || premiumPaise <= 0) {
      setError('Enter the premium amount in rupees, for example 28000.');
      return;
    }
    const body: PolicyUpdateInput = {
      name: trimmedName,
      category,
      owner: owner || null,
      insurer: insurer.trim(),
      policy_no: policyNo.trim(),
      covered: covered.trim(),
      premium_paise: premiumPaise,
      frequency,
      next_due_on: nextDue || null,
    };

    setBusy(true);
    setError(null);
    try {
      const updated = await api.updatePolicy(policy.id, body);
      onSaved(updated);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Edit policy</h2>
      <p className="panel-intro">
        Update the policy details. Marking a premium paid still advances the next due date by the
        selected frequency.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field label="Category" htmlFor="edit-policy-category">
            <select
              id="edit-policy-category"
              className="input"
              value={category}
              onChange={(event) => setCategory(event.target.value as PolicyCategory)}
            >
              {POLICY_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Policy name" htmlFor="edit-policy-name">
            <input
              id="edit-policy-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field
            label="Family member"
            htmlFor="edit-policy-owner"
            hint="Whose policy this is."
          >
            <select
              id="edit-policy-owner"
              className="input"
              value={owner}
              onChange={(event) => setOwner(event.target.value)}
            >
              <option value="">Unassigned</option>
              {(owners ?? [])
                .filter((option) => option.active || option.name === policy.owner)
                .map((option) => (
                  <option key={option.id} value={option.name}>
                    {option.name}
                  </option>
                ))}
            </select>
          </Field>
          <Field label="Insurer" htmlFor="edit-policy-insurer" hint="Optional.">
            <input
              id="edit-policy-insurer"
              className="input"
              type="text"
              value={insurer}
              onChange={(event) => setInsurer(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field label="Policy number" htmlFor="edit-policy-number" hint="Optional.">
            <input
              id="edit-policy-number"
              className="input"
              type="text"
              value={policyNo}
              onChange={(event) => setPolicyNo(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field label="Covered" htmlFor="edit-policy-covered" hint="Optional. Who or what the policy covers.">
            <input
              id="edit-policy-covered"
              className="input"
              type="text"
              value={covered}
              onChange={(event) => setCovered(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field label="Premium amount (₹)" htmlFor="edit-policy-premium">
            <input
              id="edit-policy-premium"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={premium}
              onChange={(event) => setPremium(event.target.value)}
              autoComplete="off"
            />
          </Field>
          <Field label="Frequency" htmlFor="edit-policy-frequency">
            <select
              id="edit-policy-frequency"
              className="input"
              value={frequency}
              onChange={(event) => setFrequency(event.target.value as PremiumFrequency)}
            >
              {PREMIUM_FREQUENCIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Next due on" htmlFor="edit-policy-next-due" hint="Optional.">
            <input
              id="edit-policy-next-due"
              className="input"
              type="date"
              value={nextDue}
              onChange={(event) => setNextDue(event.target.value)}
            />
          </Field>
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : 'Save changes'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
