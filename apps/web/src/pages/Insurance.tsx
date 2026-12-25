import { useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Policy,
  type PolicyCategory,
  type PolicyCreateInput,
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
import { daysUntil, dueLabel, formatDate, formatInr, rupeesToPaise } from '../format';
import {
  POLICY_CATEGORIES,
  PREMIUM_FREQUENCIES,
  frequencyLabel,
  policyCategoryLabel,
  statusLabel,
} from '../labels';
import { useApi } from '../useApi';

export default function InsurancePage() {
  const [params, setParams] = useSearchParams();
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const { data: policies, loading, error, reload } = useApi(() => api.listPolicies('all'), []);

  // Open the form when the mobile "Add new" sheet sends us here with ?new=1.
  useEffect(() => {
    if (params.get('new') === '1') {
      setShowForm(true);
      setNotice(null);
      setActionError(null);
    }
  }, [params]);

  const activeCount = policies?.filter((policy) => policy.status === 'active').length ?? 0;

  function clearNewParam() {
    if (!params.has('new')) return;
    const next = new URLSearchParams(params);
    next.delete('new');
    setParams(next, { replace: true });
  }

  function openForm() {
    setNotice(null);
    setActionError(null);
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
            ? `${activeCount} active ${activeCount === 1 ? 'policy' : 'policies'}`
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

      {showForm && <AddPolicyForm onCreated={handleCreated} onCancel={closeForm} />}

      <section className="section section-list">
        {loading ? (
          <Loading label="Loading insurance policies…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : policies && policies.length === 0 ? (
          <EmptyState title="No insurance policies yet">
            Add a policy to keep track of premiums, due dates and who is covered.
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
                  <div className="policy-action">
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
  onCreated,
  onCancel,
}: {
  onCreated: (policy: Policy) => void;
  onCancel: () => void;
}) {
  const [category, setCategory] = useState<PolicyCategory>('life');
  const [name, setName] = useState('');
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
