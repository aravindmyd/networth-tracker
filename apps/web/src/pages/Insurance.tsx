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
import { ConfirmPanel } from '../components/ConfirmPanel';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import { scrollToTop } from '../focus';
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
  IconMoreHorizontal,
  IconPlus,
  IconTrash,
  IconWallet,
} from '../components/icons';
import {
  daysUntil,
  formatInr,
  formatInrSummary,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import {
  deletePermanentlyActionLabel,
  deletePermanentlyTitle,
} from '../copy';
import {
  POLICY_STATUS_FILTERS,
  annualPremium,
  filterPolicies,
  groupRenewalReminders,
  matchesPolicyCategory,
  policyDueStatus,
  type PolicyStatusFilter,
} from '../insurance';
import { tableColumnClass } from '../tableLayout';
import {
  POLICY_CATEGORIES,
  PREMIUM_FREQUENCIES,
  frequencyLabel,
  policyCategoryLabel,
  statusLabel,
} from '../labels';
import { DocumentsPanel } from '../components/DocumentsPanel';
import { MobileSortControl, SortHeader } from '../components/TableSort';
import {
  DEFAULT_INSURANCE_SORT,
  INSURANCE_SORT_OPTIONS,
  defaultInsuranceSortDirection,
  sortInsurancePolicies,
  toggleSort,
  type InsuranceSortKey,
  type InsuranceSortState,
} from '../sorting';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';

type CategoryFilter = 'all' | PolicyCategory;

function relativeDue(dateISO: string): { text: string; tone: 'normal' | 'soon' | 'overdue' } {
  return policyDueStatus(daysUntil(dateISO));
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
  const [statusFilter, setStatusFilter] = useState<PolicyStatusFilter>('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<InsuranceSortState>(DEFAULT_INSURANCE_SORT);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [editingPolicy, setEditingPolicy] = useState<Policy | null>(null);
  const [confirmPolicyId, setConfirmPolicyId] = useState<number | null>(null);
  const [documentsPolicy, setDocumentsPolicy] = useState<Policy | null>(null);
  const [selectedPolicyId, setSelectedPolicyId] = useState<number | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const deleteTriggerRef = useRef<HTMLElement | null>(null);
  const { data: policies, loading, error, reload } = useApi(
    () => api.listPolicies('all', ownerParam, viewParam),
    [ownerParam, viewParam, viewKey],
  );

  const activePolicies = (policies ?? []).filter((policy) => policy.status === 'active');
  const activeCount = activePolicies.length;
  const confirmPolicy = policies?.find((policy) => policy.id === confirmPolicyId) ?? null;
  const selectedPolicy = policies?.find((policy) => policy.id === selectedPolicyId) ?? null;
  const hasVehicle = (policies ?? []).some((policy) =>
    matchesPolicyCategory(policy, 'vehicle'),
  );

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
    setSelectedPolicyId(null);
    setShowForm(true);
    scrollToTop();
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function resetFilters() {
    setCategory('all');
    setStatusFilter('all');
    setSearch('');
    setNotice(null);
  }

  function handleCreated(policy: Policy) {
    setShowForm(false);
    clearNewParam();
    setActionError(null);
    setNotice(`${policy.name} added.`);
    if (category !== 'all' && policy.category !== category) setCategory('all');
    if (statusFilter !== 'all') setStatusFilter('all');
    if (search.trim()) setSearch('');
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
    setSelectedPolicyId(null);
    setNotice(null);
    setActionError(null);
    setEditingPolicy(policy);
    scrollToTop();
  }

  function openDocuments(policy: Policy) {
    setShowForm(false);
    setEditingPolicy(null);
    setConfirmPolicyId(null);
    setSelectedPolicyId(null);
    setNotice(null);
    setActionError(null);
    setDocumentsPolicy(policy);
  }

  function requestDelete(policy: Policy) {
    deleteTriggerRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setShowForm(false);
    setEditingPolicy(null);
    setSelectedPolicyId(null);
    setNotice(null);
    setActionError(null);
    setConfirmPolicyId(policy.id);
  }

  function openDetails(policy: Policy) {
    setNotice(null);
    setActionError(null);
    setSelectedPolicyId(policy.id);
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
      if (selectedPolicyId === policy.id) setSelectedPolicyId(null);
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
        label: 'View details',
        icon: <IconInsurance size={16} />,
        onSelect: () => openDetails(policy),
      },
      {
        label: 'Edit policy',
        icon: <IconEdit size={16} />,
        onSelect: () => startEdit(policy),
      },
      {
        label: 'Documents',
        icon: <IconFileText size={16} />,
        onSelect: () => openDocuments(policy),
      },
      {
        label: 'Delete policy',
        icon: <IconTrash size={16} />,
        danger: true,
        onSelect: () => requestDelete(policy),
      },
    ];
  }

  function canRecordPremiumPaid(policy: Policy): boolean {
    return policy.status === 'active' && policy.premium_paise > 0;
  }

  const categoryOptions: TabOption<CategoryFilter>[] = [
    { value: 'all', label: `All (${(policies ?? []).length})` },
    ...POLICY_CATEGORIES.filter((option) => option.value !== 'other' && (option.value !== 'vehicle' || hasVehicle)).map(
      (option) => ({
        value: option.value as CategoryFilter,
        label: `${option.label} (${(policies ?? []).filter((policy) => matchesPolicyCategory(policy, option.value)).length})`,
      }),
    ),
    {
      value: 'other',
      label: `Other (${(policies ?? []).filter((policy) => matchesPolicyCategory(policy, 'other')).length})`,
    },
  ];

  const hasAnyPolicies = (policies ?? []).length > 0;
  const hasSearch = search.trim().length > 0;
  const hasFilters = category !== 'all' || statusFilter !== 'all' || hasSearch;

  const filtered = filterPolicies(
    policies ?? [],
    { category, status: statusFilter, search },
    daysUntil,
  );
  const visible = sortInsurancePolicies(filtered, sort, {
    annualPremium,
    categoryLabel: policyCategoryLabel,
    statusLabel,
  });

  function handleSort(key: InsuranceSortKey) {
    setSort((current) => toggleSort(current, key, defaultInsuranceSortDirection));
  }

  const renewalGroups = groupRenewalReminders(activePolicies, daysUntil);
  const reminderCount = renewalGroups.reduce((sum, group) => sum + group.items.length, 0);
  const hasOverdueReminder = renewalGroups.some((group) => group.label === 'Overdue');

  const subtitleParts = policies
    ? [
        `${activeCount} active ${activeCount === 1 ? 'policy' : 'policies'}`,
        view ? `${view.name} (${view.members.join(' + ')})` : owner ? `${owner}'s policies` : null,
      ].filter(Boolean)
    : [];

  const emptyTitle =
    filterName && (policies ?? []).length === 0
      ? `No insurance policies for ${filterName}`
      : hasSearch
        ? 'No policies match your search'
        : statusFilter !== 'all'
          ? `No ${POLICY_STATUS_FILTERS.find((item) => item.value === statusFilter)?.label.toLowerCase() ?? 'matching'} policies`
          : category === 'all'
            ? 'No insurance policies yet'
            : `No ${policyCategoryLabel(category)} policies`;
  const emptyBody =
    filterName && (policies ?? []).length === 0
      ? `Add a policy for ${filterName}, or switch the header to Household to see all policies.`
      : hasSearch
        ? 'Try a different policy name, insurer, policy number, covered person, or family member.'
        : hasFilters
          ? 'No policies match the selected filters. Clear filters to see every policy.'
          : 'Use Add policy to keep track of premiums, due dates and who is covered.';

  return (
    <div className="page insurance-page">
      <PageHead
        title="Insurance"
        sub={subtitleParts.join(' · ')}
        actions={
          <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
            <IconPlus size={16} /> Add policy
          </button>
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && <ErrorNote message={actionError} />}

      {confirmPolicy && (
        <ConfirmPanel
          title={deletePermanentlyTitle(confirmPolicy.name)}
          headingId="delete-policy-heading"
          onCancel={() => setConfirmPolicyId(null)}
          busy={busyId !== null}
          returnFocusRef={deleteTriggerRef}
        >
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
              {busyId === confirmPolicy.id
                ? 'Deleting…'
                : deletePermanentlyActionLabel('policy')}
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
        </ConfirmPanel>
      )}

      {editingPolicy && (
        <EditPolicyForm
          policy={editingPolicy}
          returnFocusRef={addButtonRef}
          onSaved={handleSaved}
          onCancel={() => setEditingPolicy(null)}
        />
      )}
      {showForm && !editingPolicy && (
        <AddPolicyForm
          defaultOwner={defaultOwnerName}
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      {loading && !policies ? (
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
              value={formatInrSummary(
                activePolicies.reduce((sum, policy) => sum + annualPremium(policy), 0),
              )}
              icon={<IconWallet size={20} />}
              tone="blue"
            />
            <StatCard
              label="Renewals in 30 days"
              value={reminderCount}
              icon={<IconBell size={20} />}
              tone={hasOverdueReminder ? 'red' : 'green'}
            />
          </div>

          {renewalGroups.length > 0 && (
            <section className="card renewal-card" aria-labelledby="renewal-reminders-title">
              <div className="card-head">
                <div>
                  <h2 id="renewal-reminders-title">Renewal reminders</h2>
                  <p className="card-sub">
                    {reminderCount} {reminderCount === 1 ? 'policy' : 'policies'} due in the next
                    30 days or overdue
                  </p>
                </div>
              </div>
              <div className="upcoming-groups">
                {renewalGroups.map((group) => (
                  <div className="upcoming-group" key={group.label}>
                    <h3 className="upcoming-group-title renewal-group-title">
                      <span>{group.label}</span>
                      <span className="renewal-group-count fig">({group.items.length})</span>
                    </h3>
                    <ul className="upcoming-list">
                      {group.items.map(({ policy, days }) => {
                        const due = policy.next_due_on ? relativeDue(policy.next_due_on) : null;
                        const isOverdue = days < 0;
                        return (
                          <li key={policy.id} className="upcoming-item">
                            <div className="renewal-row">
                              <span
                                className={`upcoming-icon${isOverdue ? ' upcoming-icon-overdue' : ''}`}
                                aria-hidden="true"
                              >
                                <IconInsurance size={16} />
                              </span>
                              <div className="upcoming-main">
                                <button
                                  type="button"
                                  className="renewal-title-btn"
                                  onClick={() => openDetails(policy)}
                                >
                                  {policy.name}
                                </button>
                                <div className="upcoming-meta">
                                  {policy.insurer && (
                                    <>
                                      <span>{policy.insurer}</span>
                                      {' · '}
                                    </>
                                  )}
                                  <span>{formatShortDate(policy.next_due_on)}</span>
                                  {due && (
                                    <>
                                      {' · '}
                                      <span className={due.tone === 'overdue' ? 'upcoming-overdue-text' : undefined}>
                                        {due.text}
                                      </span>
                                    </>
                                  )}
                                </div>
                              </div>
                              {policy.premium_paise > 0 && (
                                <span className="upcoming-amount fig">
                                  {formatInr(policy.premium_paise)}
                                </span>
                              )}
                              <div className="renewal-actions">
                                <button
                                  type="button"
                                  className="btn-outline btn-sm"
                                  onClick={() => void markPaid(policy)}
                                  disabled={busyId !== null || policy.premium_paise <= 0}
                                >
                                  Record paid
                                </button>
                                <button
                                  type="button"
                                  className="btn-quiet btn-sm"
                                  onClick={() => openDetails(policy)}
                                >
                                  View
                                </button>
                              </div>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ))}
              </div>
            </section>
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
            <div className="filter-controls">
              <label className="search-field">
                <span className="sr-only">Search policies</span>
                <input
                  type="search"
                  className="input"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search policies…"
                  aria-label="Search policies"
                />
              </label>
              <label className="status-select-wrap insurance-status-select">
                <span className="sr-only">Policy status</span>
                <select
                  className="input"
                  value={statusFilter}
                  onChange={(event) => {
                    setStatusFilter(event.target.value as PolicyStatusFilter);
                    setNotice(null);
                  }}
                  aria-label="Filter policies by status"
                >
                  {POLICY_STATUS_FILTERS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              {hasFilters && (
                <button
                  type="button"
                  className="btn-quiet btn-sm"
                  onClick={resetFilters}
                >
                  Reset
                </button>
              )}
              <MobileSortControl
                label="Sort policies"
                options={INSURANCE_SORT_OPTIONS}
                sort={sort}
                defaultDirection={defaultInsuranceSortDirection}
                onChange={setSort}
              />
            </div>
          </div>

          {filtered.length === 0 ? (
            <div className="card empty-card">
              <EmptyState
                title={emptyTitle}
                action={
                  !hasAnyPolicies || !hasFilters
                    ? { label: 'Add policy', onClick: openForm }
                    : undefined
                }
                secondaryAction={
                  hasFilters ? { label: 'Clear filters', onClick: resetFilters } : undefined
                }
              >
                <p>{emptyBody}</p>
              </EmptyState>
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
                      <SortHeader label="Policy" column="name" sort={sort} onSort={handleSort} />
                      <SortHeader
                        label="Provider"
                        column="provider"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader label="Type" column="type" sort={sort} onSort={handleSort} />
                      <SortHeader
                        label="Premium (annual)"
                        column="premium"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader
                        label="Next due"
                        column="due"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader label="Status" column="status" sort={sort} onSort={handleSort} />
                      <th scope="col" className={tableColumnClass('actions')}>
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((policy) => {
                      const annual = annualPremium(policy);
                      const due = policy.next_due_on ? relativeDue(policy.next_due_on) : null;
                      return (
                        <tr key={policy.id}>
                          <td>
                            <div className="table-primary-text">
                              <button
                                type="button"
                                className="policy-name-btn"
                                onClick={() => openDetails(policy)}
                              >
                                {policy.name}
                              </button>
                            </div>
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
                          <td className={tableColumnClass('num')}>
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
                          <td className="cell-actions">
                            {canRecordPremiumPaid(policy) && (
                              <button
                                type="button"
                                className="btn-outline btn-sm record-payment-btn"
                                aria-label={`Record paid for ${policy.name}`}
                                onClick={() => void markPaid(policy)}
                                disabled={busyId !== null}
                              >
                                Record paid
                              </button>
                            )}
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
                {visible.map((policy) => {
                  const annual = annualPremium(policy);
                  const due = policy.next_due_on ? relativeDue(policy.next_due_on) : null;
                  return (
                    <div className="mobile-card policy-mobile-card" key={policy.id}>
                      <div className="mobile-card-row">
                        <div className="mobile-card-main">
                          <div className="mobile-card-title">
                            <button
                              type="button"
                              className="policy-name-btn"
                              onClick={() => openDetails(policy)}
                            >
                              {policy.name}
                            </button>
                          </div>
                          <div className="mobile-card-meta">
                            {[policy.insurer, policyCategoryLabel(policy.category), policy.policy_no]
                              .filter(Boolean)
                              .join(' · ')}
                          </div>
                        </div>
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
                      <div className="mobile-card-actions">
                        {canRecordPremiumPaid(policy) && (
                          <button
                            type="button"
                            className="btn-outline btn-sm record-payment-btn"
                            aria-label={`Record paid for ${policy.name}`}
                            onClick={() => void markPaid(policy)}
                            disabled={busyId !== null}
                          >
                            Record paid
                          </button>
                        )}
                        <ActionMenu
                          label={`Actions for ${policy.name}`}
                          actions={rowActions(policy)}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}

          <button type="button" className="fab" onClick={openForm} aria-label="Add policy">
            <IconPlus size={24} />
          </button>
        </>
      ) : null}

      <Sheet
        open={Boolean(selectedPolicy)}
        title={selectedPolicy ? selectedPolicy.name : 'Policy details'}
        onClose={() => setSelectedPolicyId(null)}
      >
        {selectedPolicy && (() => {
          const annual = annualPremium(selectedPolicy);
          const due = selectedPolicy.next_due_on ? relativeDue(selectedPolicy.next_due_on) : null;
          return (
            <div className="policy-detail-sheet">
              <div className="policy-detail-badges">
                <span className="policy-detail-category">
                  {policyCategoryLabel(selectedPolicy.category)}
                </span>
                <span
                  className={`status-pill ${
                    selectedPolicy.status === 'active' ? 'status-active' : 'status-muted'
                  }`}
                >
                  {statusLabel(selectedPolicy.status)}
                </span>
                {due && (
                  <span className={`policy-detail-due due-${due.tone}`}>{due.text}</span>
                )}
              </div>

              <dl className="policy-detail-grid">
                <div className="policy-detail-item">
                  <dt>Insurer</dt>
                  <dd>{selectedPolicy.insurer || <span className="muted">Not set</span>}</dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Policy number</dt>
                  <dd className="fig">{selectedPolicy.policy_no || <span className="muted">Not set</span>}</dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Covered</dt>
                  <dd>{selectedPolicy.covered || <span className="muted">Not set</span>}</dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Family member</dt>
                  <dd>{selectedPolicy.owner || <span className="muted">Unassigned</span>}</dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Premium</dt>
                  <dd>
                    {selectedPolicy.premium_paise > 0 ? (
                      <>
                        <div className="fig strong">{formatInr(selectedPolicy.premium_paise)}</div>
                        {selectedPolicy.frequency !== 'annual' && (
                          <div className="policy-detail-sub fig">
                            {formatInr(annual)} / year
                          </div>
                        )}
                      </>
                    ) : (
                      <span className="muted">Not set</span>
                    )}
                  </dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Frequency</dt>
                  <dd>{frequencyLabel(selectedPolicy.frequency)}</dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Next due date</dt>
                  <dd>
                    {selectedPolicy.next_due_on ? (
                      <>
                        <div className="fig">{formatShortDate(selectedPolicy.next_due_on)}</div>
                        {due && (
                          <div className={`policy-detail-sub due-${due.tone}`}>{due.text}</div>
                        )}
                      </>
                    ) : (
                      <span className="muted">Not set</span>
                    )}
                  </dd>
                </div>
                <div className="policy-detail-item">
                  <dt>Status</dt>
                  <dd>{statusLabel(selectedPolicy.status)}</dd>
                </div>
              </dl>

              {actionError && <ErrorNote message={actionError} />}

              <div className="policy-detail-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => void markPaid(selectedPolicy)}
                  disabled={busyId !== null || selectedPolicy.premium_paise <= 0}
                >
                  <IconCheck size={16} /> Record premium paid
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => startEdit(selectedPolicy)}
                >
                  <IconEdit size={16} /> Edit policy
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => openDocuments(selectedPolicy)}
                >
                  <IconFileText size={16} /> Documents
                </button>
                <ActionMenu
                  label="More actions"
                  buttonClassName="btn-quiet"
                  trigger={
                    <>
                      <IconMoreHorizontal size={16} />
                      <span>More actions</span>
                    </>
                  }
                  actions={[
                    {
                      label: 'Delete policy',
                      icon: <IconTrash size={16} />,
                      danger: true,
                      onSelect: () => requestDelete(selectedPolicy),
                    },
                  ]}
                />
              </div>
            </div>
          );
        })()}
      </Sheet>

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

type PolicyErrors = {
  name: string;
  premium: string;
};

const POLICY_ERROR_ORDER: readonly (keyof PolicyErrors)[] = ['name', 'premium'];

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
  const [errors, setErrors] = useState<FieldErrors<keyof PolicyErrors>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fieldIds: Record<keyof PolicyErrors, string> = {
    name: 'policy-name',
    premium: 'policy-premium',
  };

  function clearFieldError(field: keyof PolicyErrors) {
    setErrors((current) => (current[field] ? { ...current, [field]: undefined } : current));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    const premiumPaise = rupeesToPaise(premium);
    const nextErrors: FieldErrors<keyof PolicyErrors> = {};
    if (!trimmedName) nextErrors.name = 'Enter a name for the policy.';
    if (premiumPaise === null || premiumPaise <= 0) {
      nextErrors.premium = 'Enter the premium amount in rupees, for example 28000.';
    }
    if (Object.values(nextErrors).some(Boolean)) {
      setErrors(nextErrors);
      setError(null);
      window.requestAnimationFrame(() =>
        focusInvalidField(nextErrors, POLICY_ERROR_ORDER, fieldIds),
      );
      return;
    }
    setErrors({});
    const body: PolicyCreateInput = {
      name: trimmedName,
      category,
      premium_paise: premiumPaise ?? 0,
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
    <FormSheet
      open
      title="Add policy"
      intro="Keep the premium and next due date in one place. Marking a premium paid advances the next due date by the payment frequency."
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Add policy"
      busyLabel="Adding policy…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
      returnFocusRef={returnFocusRef}
    >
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
          <Field label="Policy name" htmlFor="policy-name" error={errors.name}>
            <input
              id="policy-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              placeholder="e.g. Term life cover"
              autoComplete="off"
              {...invalidFieldProps('policy-name', errors.name)}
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
          <Field
            label="Premium amount (₹)"
            htmlFor="policy-premium"
            hint="Used when you mark a premium paid."
            error={errors.premium}
          >
            <input
              id="policy-premium"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={premium}
              onChange={(event) => {
                setPremium(event.target.value);
                clearFieldError('premium');
              }}
              placeholder="e.g. 28000"
              autoComplete="off"
              {...invalidFieldProps('policy-premium', errors.premium)}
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
    </FormSheet>
  );
}

function EditPolicyForm({
  policy,
  returnFocusRef,
  onSaved,
  onCancel,
}: {
  policy: Policy;
  returnFocusRef?: RefObject<HTMLElement | null>;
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
  const [errors, setErrors] = useState<FieldErrors<keyof PolicyErrors>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fieldIds: Record<keyof PolicyErrors, string> = {
    name: 'edit-policy-name',
    premium: 'edit-policy-premium',
  };

  function clearFieldError(field: keyof PolicyErrors) {
    setErrors((current) => (current[field] ? { ...current, [field]: undefined } : current));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    const premiumPaise = rupeesToPaise(premium);
    const nextErrors: FieldErrors<keyof PolicyErrors> = {};
    if (!trimmedName) nextErrors.name = 'Enter a name for the policy.';
    if (premiumPaise === null || premiumPaise <= 0) {
      nextErrors.premium = 'Enter the premium amount in rupees, for example 28000.';
    }
    if (Object.values(nextErrors).some(Boolean)) {
      setErrors(nextErrors);
      setError(null);
      window.requestAnimationFrame(() =>
        focusInvalidField(nextErrors, POLICY_ERROR_ORDER, fieldIds),
      );
      return;
    }
    setErrors({});
    const body: PolicyUpdateInput = {
      name: trimmedName,
      category,
      owner: owner || null,
      insurer: insurer.trim(),
      policy_no: policyNo.trim(),
      covered: covered.trim(),
      premium_paise: premiumPaise ?? 0,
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
    <FormSheet
      open
      title="Edit policy"
      intro="Update the policy details. Marking a premium paid still advances the next due date by the selected frequency."
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Save changes"
      busyLabel="Saving…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
      returnFocusRef={returnFocusRef}
    >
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
          <Field label="Policy name" htmlFor="edit-policy-name" error={errors.name}>
            <input
              id="edit-policy-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              autoComplete="off"
              {...invalidFieldProps('edit-policy-name', errors.name)}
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
          <Field
            label="Premium amount (₹)"
            htmlFor="edit-policy-premium"
            error={errors.premium}
          >
            <input
              id="edit-policy-premium"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={premium}
              onChange={(event) => {
                setPremium(event.target.value);
                clearFieldError('premium');
              }}
              autoComplete="off"
              {...invalidFieldProps('edit-policy-premium', errors.premium)}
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
    </FormSheet>
  );
}
