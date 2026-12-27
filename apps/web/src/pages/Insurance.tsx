import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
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
import { FormPanel } from '../components/FormPanel';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  Sheet,
  StatCard,
  Tabs,
  type MenuAction,
  type TabOption,
} from '../components/ui';
import {
  IconBell,
  IconCheck,
  IconEdit,
  IconFileText,
  IconInsurance,
  IconPlus,
  IconTrash,
  IconWallet,
} from '../components/icons';
import {
  daysUntil,
  formatInr,
  formatShortDate,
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
import { DocumentsPanel } from '../components/DocumentsPanel';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type CategoryFilter = 'all' | PolicyCategory;

const FREQUENCY_MULTIPLIER: Record<string, number> = {
  monthly: 12,
  quarterly: 4,
  half_yearly: 2,
  annual: 1,
  yearly: 1,
  semi_annual: 2,
};

function annualPremium(policy: Policy): number {
  return policy.premium_paise * (FREQUENCY_MULTIPLIER[policy.frequency] ?? 1);
}

function relativeDue(dateISO: string): { text: string; tone: 'normal' | 'soon' | 'overdue' } {
  const days = daysUntil(dateISO);
  if (days === null) return { text: '', tone: 'normal' };
  if (days < 0) {
    const n = Math.abs(days);
    return { text: `overdue by ${n} ${n === 1 ? 'day' : 'days'}`, tone: 'overdue' };
  }
  if (days === 0) return { text: 'due today', tone: 'overdue' };
  if (days <= 30) return { text: `in ${days} ${days === 1 ? 'day' : 'days'}`, tone: 'soon' };
  return { text: `in ${days} days`, tone: 'normal' };
}

export default function InsurancePage() {
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const filterName = view ? view.name : owner;
  const [params, setParams] = useSearchParams();
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [editingPolicy, setEditingPolicy] = useState<Policy | null>(null);
  const [confirmPolicyId, setConfirmPolicyId] = useState<number | null>(null);
  const [documentsPolicy, setDocumentsPolicy] = useState<Policy | null>(null);
  const cancelDeleteRef = useRef<HTMLButtonElement>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (confirmPolicyId === null) return;
    const frame = window.requestAnimationFrame(() => {
      cancelDeleteRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [confirmPolicyId]);
  const { data: policies, loading, error, reload } = useApi(
    () => api.listPolicies('all', ownerParam, viewParam),
    [ownerParam, viewParam, viewKey],
  );

  const activePolicies = (policies ?? []).filter((policy) => policy.status === 'active');
  const activeCount = activePolicies.length;
  const confirmPolicy = policies?.find((policy) => policy.id === confirmPolicyId) ?? null;
  const hasVehicle = (policies ?? []).some((policy) => policy.category === 'vehicle');

  // If the last vehicle policy is removed, fall back to All instead of an empty hidden filter.
  useEffect(() => {
    if (policies && category === 'vehicle' && !hasVehicle) setCategory('all');
  }, [category, hasVehicle, policies]);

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
    window.scrollTo(0, 0);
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
    if (category !== 'all' && policy.category !== category) setCategory('all');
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
      if (documentsPolicy?.id === policy.id) setDocumentsPolicy(null);
      setNotice(`${policy.name} deleted permanently.`);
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

  function rowActions(policy: Policy): MenuAction[] {
    return [
      {
        label: 'Mark premium paid',
        icon: <IconCheck size={16} />,
        onSelect: () => void markPaid(policy),
        disabled: busyId !== null || policy.premium_paise <= 0,
      },
      {
        label: 'Edit policy',
        icon: <IconEdit size={16} />,
        onSelect: () => startEdit(policy),
      },
      {
        label: 'Documents',
        icon: <IconFileText size={16} />,
        onSelect: () => {
          setShowForm(false);
          setEditingPolicy(null);
          setConfirmPolicyId(null);
          setNotice(null);
          setActionError(null);
          setDocumentsPolicy(policy);
        },
      },
      {
        label: 'Delete policy',
        icon: <IconTrash size={16} />,
        danger: true,
        onSelect: () => {
          setShowForm(false);
          setEditingPolicy(null);
          setNotice(null);
          setActionError(null);
          setConfirmPolicyId(policy.id);
        },
      },
    ];
  }

  const categoryOptions: TabOption<CategoryFilter>[] = [
    { value: 'all', label: `All (${(policies ?? []).length})` },
    ...POLICY_CATEGORIES.filter((option) => option.value !== 'other' && (option.value !== 'vehicle' || hasVehicle)).map(
      (option) => ({
        value: option.value as CategoryFilter,
        label: `${option.label} (${(policies ?? []).filter((policy) => policy.category === option.value).length})`,
      }),
    ),
    {
      value: 'other',
      label: `Other (${(policies ?? []).filter((policy) => policy.category === 'other').length})`,
    },
  ];

  const filtered = (policies ?? []).filter(
    (policy) => category === 'all' || policy.category === category,
  );

  const reminders = activePolicies
    .filter((policy) => {
      if (!policy.next_due_on) return false;
      const days = daysUntil(policy.next_due_on);
      return days !== null && days <= 30;
    })
    .sort((a, b) => (a.next_due_on ?? '').localeCompare(b.next_due_on ?? ''));

  const subtitleParts = policies
    ? [
        `${activeCount} active ${activeCount === 1 ? 'policy' : 'policies'}`,
        view ? `${view.name} (${view.members.join(' + ')})` : owner ? `${owner}'s policies` : null,
      ].filter(Boolean)
    : [];

  const emptyTitle =
    filterName && (policies ?? []).length === 0
      ? `No insurance policies for ${filterName}`
      : category === 'all'
        ? 'No insurance policies yet'
        : `No ${policyCategoryLabel(category)} policies`;
  const emptyBody =
    filterName && (policies ?? []).length === 0
      ? `Add a policy for ${filterName}, or switch the header to Household to see all policies.`
      : category === 'all'
        ? 'Use Add policy to keep track of premiums, due dates and who is covered.'
        : 'No policies match this category. Choose All to see every policy.';

  const isFormOpen = showForm || Boolean(editingPolicy);

  return (
    <div className="page insurance-page">
      <PageHead
        title="Insurance"
        sub={subtitleParts.join(' · ')}
        actions={
          !isFormOpen ? (
            <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
              <IconPlus size={16} /> Add policy
            </button>
          ) : undefined
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && <ErrorNote message={actionError} />}

      {confirmPolicy && (
        <section
          className="panel confirm-panel confirm-panel-danger"
          role="group"
          aria-labelledby="delete-policy-heading"
        >
          <h2 id="delete-policy-heading">Delete {confirmPolicy.name} permanently?</h2>
          <p className="panel-intro">
            This permanently deletes the policy and any premium payments recorded for it. This
            cannot be undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void removePolicy(confirmPolicy)}
              disabled={busyId !== null}
            >
              {busyId === confirmPolicy.id ? 'Deleting…' : 'Delete policy permanently'}
            </button>
            <button
              ref={cancelDeleteRef}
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

      {editingPolicy ? (
        <EditPolicyForm
          policy={editingPolicy}
          returnFocusRef={addButtonRef}
          onSaved={handleSaved}
          onCancel={() => setEditingPolicy(null)}
        />
      ) : showForm ? (
        <AddPolicyForm
          defaultOwner={defaultOwnerName}
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      ) : loading && !policies ? (
        <Loading label="Loading insurance policies…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : policies ? (
        <>
          <div className="summary-cards summary-cards-3 insurance-summary">
            <StatCard
              label="Active policies"
              value={activeCount}
              icon={<IconInsurance size={20} />}
              tone="blue"
            />
            <StatCard
              label="Annual premium"
              value={formatInr(
                activePolicies.reduce((sum, policy) => sum + annualPremium(policy), 0),
              )}
              icon={<IconWallet size={20} />}
              tone="blue"
            />
            <StatCard
              label="Renewals in 30 days"
              value={reminders.length}
              icon={<IconBell size={20} />}
              tone={reminders.some((policy) => (daysUntil(policy.next_due_on ?? '') ?? 1) < 0) ? 'red' : 'green'}
            />
          </div>

          {reminders.length > 0 && (
            <div className="renewal-banner" role="status">
              <span className="renewal-banner-icon">
                <IconBell size={18} />
              </span>
              <div>
                <strong>Renewal reminders</strong>
                <div className="renewal-banner-list">
                  {reminders.map((policy) => {
                    const due = relativeDue(policy.next_due_on ?? '');
                    return (
                      <span key={policy.id} className={due.tone === 'overdue' ? 'loss' : undefined}>
                        {policy.name} — {formatShortDate(policy.next_due_on)} ({due.text})
                      </span>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          <div className="filter-bar insurance-filter-bar">
            <Tabs
              label="Policy category"
              variant="pills"
              value={category}
              options={categoryOptions}
              onChange={(value) => {
                setCategory(value);
                setNotice(null);
              }}
              className="filter-pills"
            />
          </div>

          {filtered.length === 0 ? (
            <div className="card empty-card">
              <EmptyState title={emptyTitle}>{emptyBody}</EmptyState>
            </div>
          ) : (
            <>
              <div
                className="table-card desktop-only"
                role="region"
                aria-label="Insurance policies table"
                tabIndex={0}
              >
                <table className="data-table insurance-table">
                  <thead>
                    <tr>
                      <th scope="col">Policy</th>
                      <th scope="col">Provider</th>
                      <th scope="col">Type</th>
                      <th scope="col" className="num">Premium (annual)</th>
                      <th scope="col">Next due</th>
                      <th scope="col">Status</th>
                      <th scope="col">
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((policy) => {
                      const annual = annualPremium(policy);
                      const due = policy.next_due_on ? relativeDue(policy.next_due_on) : null;
                      return (
                        <tr key={policy.id}>
                          <td>
                            <div className="table-primary-text">{policy.name}</div>
                            <div className="table-secondary-text">
                              {policy.policy_no ? `Policy ${policy.policy_no}` : 'No policy number'}
                              {policy.owner ? ` · ${policy.owner}` : ''}
                            </div>
                          </td>
                          <td>{policy.insurer || <span className="muted">—</span>}</td>
                          <td>{policyCategoryLabel(policy.category)}</td>
                          <td className="num">
                            {annual > 0 ? (
                              <>
                                <div className="fig strong">{formatInr(annual)}</div>
                                {policy.frequency !== 'annual' && (
                                  <div className="table-secondary-text">
                                    {formatInr(policy.premium_paise)} {frequencyLabel(policy.frequency).toLowerCase()}
                                  </div>
                                )}
                              </>
                            ) : (
                              <span className="muted">Not set</span>
                            )}
                          </td>
                          <td>
                            {policy.next_due_on ? (
                              <>
                                <div className="fig">{formatShortDate(policy.next_due_on)}</div>
                                <div className={`table-secondary-text due-${due?.tone ?? 'normal'}`}>
                                  ({due?.text})
                                </div>
                              </>
                            ) : (
                              <span className="muted">Not set</span>
                            )}
                          </td>
                          <td>
                            <span
                              className={`status-pill ${
                                policy.status === 'active' ? 'status-active' : 'status-muted'
                              }`}
                            >
                              {statusLabel(policy.status)}
                            </span>
                          </td>
                          <td className="cell-action">
                            <ActionMenu
                              label={`Actions for ${policy.name}`}
                              actions={rowActions(policy)}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mobile-card-list insurance-mobile-list">
                {filtered.map((policy) => {
                  const annual = annualPremium(policy);
                  const due = policy.next_due_on ? relativeDue(policy.next_due_on) : null;
                  return (
                    <div className="mobile-card policy-mobile-card" key={policy.id}>
                      <div className="mobile-card-row">
                        <div className="mobile-card-main">
                          <div className="mobile-card-title">{policy.name}</div>
                          <div className="mobile-card-meta">
                            {[policy.insurer, policyCategoryLabel(policy.category), policy.policy_no]
                              .filter(Boolean)
                              .join(' · ')}
                          </div>
                        </div>
                        <ActionMenu
                          label={`Actions for ${policy.name}`}
                          actions={rowActions(policy)}
                        />
                      </div>
                      <div className="policy-mobile-grid">
                        <div>
                          <div className="mobile-kv-label">Premium (annual)</div>
                          <div className="fig strong">
                            {annual > 0 ? formatInr(annual) : 'Not set'}
                          </div>
                        </div>
                        <div>
                          <div className="mobile-kv-label">Next due</div>
                          <div className="fig">
                            {policy.next_due_on ? formatShortDate(policy.next_due_on) : 'Not set'}
                          </div>
                          {due && (
                            <div className={`table-secondary-text due-${due.tone}`}>
                              ({due.text})
                            </div>
                          )}
                        </div>
                        <div>
                          <span
                            className={`status-pill ${
                              policy.status === 'active' ? 'status-active' : 'status-muted'
                            }`}
                          >
                            {statusLabel(policy.status)}
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}

          {!showForm && (
            <button type="button" className="fab" onClick={openForm} aria-label="Add policy">
              <IconPlus size={24} />
            </button>
          )}
        </>
      ) : null}

      <Sheet
        open={Boolean(documentsPolicy)}
        title={documentsPolicy ? `${documentsPolicy.name} documents` : 'Documents'}
        onClose={() => setDocumentsPolicy(null)}
        size="wide"
      >
        {documentsPolicy && (
          <DocumentsPanel
            kind="insurance_policy"
            entityId={documentsPolicy.id}
            embedded
          />
        )}
      </Sheet>
    </div>
  );
}

function AddPolicyForm({
  defaultOwner,
  returnFocusRef,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  returnFocusRef?: RefObject<HTMLElement | null>;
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
    <FormPanel
      title="Add policy"
      intro="Keep the premium and next due date in one place. Marking a premium paid advances the next due date by the payment frequency."
      onCancel={onCancel}
      busy={busy}
      returnFocusRef={returnFocusRef}
      showHeaderCancel={false}
    >
      <form className="form edit-form" onSubmit={handleSubmit} noValidate>
        <section className="edit-form-section">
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
            hint="Whose policy this is. Filters with the global family member selector."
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
              placeholder="e.g. Asha"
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
        </section>
        {error && <ErrorNote message={error} />}
        <div className="form-actions edit-form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding policy…' : 'Add policy'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </FormPanel>
  );
}

function EditPolicyForm({
  policy,
  returnFocusRef,
  onSaved,
  onCancel,
}: {
  policy: Policy;
  returnFocusRef: RefObject<HTMLButtonElement | null>;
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
    <FormPanel
      title="Edit policy"
      intro="Update the policy details. Marking a premium paid still advances the next due date by the selected frequency."
      returnFocusRef={returnFocusRef}
      onCancel={onCancel}
      busy={busy}
      showHeaderCancel={false}
    >
      <form className="form edit-form" onSubmit={handleSubmit} noValidate>
        <section className="edit-form-section">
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
        </section>
        {error && <ErrorNote message={error} />}
        <div className="form-actions edit-form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : 'Save changes'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </FormPanel>
  );
}
