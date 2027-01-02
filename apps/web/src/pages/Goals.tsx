import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type AssetCategory,
  type Goal,
  type GoalCreateInput,
  type GoalLinkIn,
  type GoalStatus,
} from '../api';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import {
  IconCalendar,
  IconCoins,
  IconEdit,
  IconPiggyBank,
  IconPlus,
  IconTrash,
  IconUsers,
} from '../components/icons';
import {
  EmptyState,
  ErrorBlock,
  Field,
  Loading,
  Money,
  Notice,
  PageHead,
  StatCard,
  Tabs,
} from '../components/ui';
import { focusInvalidField, invalidFieldProps, type FieldErrors } from '../formErrors';
import {
  currentMonthKolkata,
  formatInrSummary,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import {
  buildCashflowTrend,
  computeEmergencyRunway,
  liquidAssetsTotalPaise,
  recentMonthKeys,
} from '../analytics';
import {
  goalLinkLabel,
  goalPaceView,
  goalProgressBarValue,
  goalProgressPctLabel,
  goalRemainingView,
  goalStatusClass,
  goalStatusLabel,
  goalTimeLeftView,
  summarizeGoalsByMember,
  validateGoalDraft,
  type GoalDraft,
  type GoalDraftLink,
} from '../goals';
import { categoryLabel } from '../labels';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';
import './GoalsElevation.css';

const STATUS_OPTIONS = [
  { value: 'active', label: 'Active' },
  { value: 'achieved', label: 'Achieved' },
  { value: 'paused', label: 'Paused' },
  { value: 'archived', label: 'Archived' },
] satisfies { value: GoalStatus; label: string }[];

const emptyDraft = (): GoalDraft => ({
  name: '',
  target: '',
  target_date: '',
  owner: '',
  status: 'active',
  notes: '',
  links: [],
});

function draftFromGoal(goal: Goal): GoalDraft {
  return {
    id: goal.id,
    name: goal.name,
    target: paiseToRupeesInput(goal.target_amount_paise),
    target_date: goal.target_date ?? '',
    owner: goal.owner ?? '',
    status: goal.status as GoalStatus,
    notes: goal.notes ?? '',
    links: goal.links.map((link) => ({
      link_type: link.link_type as GoalDraftLink['link_type'],
      target: link.link_type === 'asset' ? String(link.asset_id) : (link.category ?? ''),
      allocation_pct: String(link.allocation_pct),
    })),
  };
}

export default function GoalsPage() {
  const scope = useOwnerFilter();
  const [searchParams, setSearchParams] = useSearchParams();
  const [status, setStatus] = useState<GoalStatus>('active');
  const [draft, setDraft] = useState<GoalDraft | null>(null);
  const [removeTarget, setRemoveTarget] = useState<Goal | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors<string>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const pendingFocusAfterRemoveRef = useRef<number | null>(null);
  const { data: result, loading, error, reload } = useApi(
    () => api.listGoals(status, scope.owner, scope.viewId),
    [status, scope.owner, scope.viewId],
  );
  const {
    data: summary,
    error: summaryError,
    reload: reloadSummary,
  } = useApi(
    () => api.goalsSummary(scope.owner, scope.viewId),
    [scope.owner, scope.viewId],
  );
  const { data: assets } = useApi(() => api.listAssets('active'), []);
  const runwayMonths = useMemo(() => recentMonthKeys(currentMonthKolkata(), 6), []);
  const { data: runwaySummaryRows } = useApi(
    () =>
      runwayMonths.length > 0
        ? Promise.all(
            runwayMonths.map((m) =>
              api
                .moneyFlowSummary({
                  month: m,
                  owner: scope.owner,
                  viewId: scope.viewId,
                })
                .then((row) => ({ month: m, spentPaise: row.spent_paise }))
                .catch(() => null),
            ),
          )
        : Promise.resolve(null),
    [runwayMonths, scope.owner, scope.viewId],
  );
  const activeAssets = assets ?? [];
  const liquidAssetsPaise = useMemo(
    () => liquidAssetsTotalPaise(activeAssets),
    [activeAssets],
  );
  const emergencyRunway = useMemo(() => {
    const expenseByMonth: Record<string, number> = {};
    for (const row of runwaySummaryRows ?? []) {
      if (row) expenseByMonth[row.month] = row.spentPaise;
    }
    const trend = buildCashflowTrend(runwayMonths, {}, expenseByMonth);
    return {
      ...computeEmergencyRunway(liquidAssetsPaise, trend.avgMonthlyExpensePaise),
      avgMonthlyExpensePaise: trend.avgMonthlyExpensePaise,
    };
  }, [runwaySummaryRows, runwayMonths, liquidAssetsPaise]);
  const runwayStatusMeta =
    emergencyRunway.status === 'strong'
      ? { label: 'Strong', cls: 'status-active' }
      : emergencyRunway.status === 'moderate'
        ? { label: 'Moderate', cls: 'status-paused' }
        : emergencyRunway.status === 'low'
          ? { label: 'Low', cls: 'goal-runway-low' }
          : { label: 'No spend data', cls: 'status-muted' };
  const assetsById = useMemo(
    () => new Map(activeAssets.map((asset) => [asset.id, asset])),
    [activeAssets],
  );
  const categories = useMemo(
    () =>
      [...new Set(activeAssets.map((asset) => asset.category))].sort((a, b) =>
        categoryLabel(a).localeCompare(categoryLabel(b)),
      ),
    [activeAssets],
  );

  function reloadAll() {
    reload();
    reloadSummary();
  }

  function clearFieldError(key: string) {
    setFieldErrors((current) => {
      if (!current[key]) return current;
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  function clearLinkErrors() {
    setFieldErrors((current) => {
      const next: FieldErrors<string> = {};
      for (const [key, value] of Object.entries(current)) {
        if (!key.startsWith('link-')) next[key] = value;
      }
      return next;
    });
  }

  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    setActionError(null);
    setFieldErrors({});
    setServerError(null);
    setDraft({ ...emptyDraft(), owner: scope.defaultOwnerName || '' });
    const next = new URLSearchParams(searchParams);
    next.delete('new');
    setSearchParams(next, { replace: true });
  }, [scope.defaultOwnerName, searchParams, setSearchParams]);

  useEffect(() => {
    const removedId = pendingFocusAfterRemoveRef.current;
    if (removedId === null || loading) return;
    if (result?.items.some((goal) => goal.id === removedId)) return;
    pendingFocusAfterRemoveRef.current = null;
    window.requestAnimationFrame(() => {
      const firstEdit = document.querySelector<HTMLElement>('.goal-card .goal-icon-btn');
      (firstEdit ?? addRef.current)?.focus();
    });
  }, [result, loading]);

  function openCreate() {
    setActionError(null);
    setFieldErrors({});
    setServerError(null);
    setDraft({ ...emptyDraft(), owner: scope.defaultOwnerName || '' });
  }

  function openEdit(goal: Goal) {
    setActionError(null);
    setFieldErrors({});
    setServerError(null);
    setDraft(draftFromGoal(goal));
  }

  function updateLink(index: number, patch: Partial<GoalDraftLink>) {
    setDraft(
      (current) =>
        current && {
          ...current,
          links: current.links.map((link, i) =>
            i === index
              ? { ...link, ...patch, ...(patch.link_type ? { target: '' } : {}) }
              : link,
          ),
        },
    );
    if (patch.link_type !== undefined || patch.target !== undefined) {
      clearFieldError(`link-${index}-target`);
    }
    if (patch.allocation_pct !== undefined) {
      clearFieldError(`link-${index}-pct`);
    }
  }

  function addLink() {
    setDraft(
      (current) =>
        current && {
          ...current,
          links: [
            ...current.links,
            { link_type: 'asset', target: '', allocation_pct: '100' },
          ],
        },
    );
  }

  function removeLink(index: number) {
    setDraft(
      (current) =>
        current && {
          ...current,
          links: current.links.filter((_, i) => i !== index),
        },
    );
    clearLinkErrors();
  }

  async function saveGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    const { errors, order } = validateGoalDraft(draft);
    const fieldIds: Record<string, string> = {
      name: 'goal-name',
      target: 'goal-target',
    };
    draft.links.forEach((_, index) => {
      fieldIds[`link-${index}-target`] = `goal-link-target-${index}`;
      fieldIds[`link-${index}-pct`] = `goal-link-pct-${index}`;
    });
    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      setServerError(null);
      focusInvalidField(errors, order, fieldIds);
      return;
    }
    const amount = rupeesToPaise(draft.target);
    if (amount === null) return;
    const links: GoalLinkIn[] = draft.links.map((link) =>
      link.link_type === 'asset'
        ? {
            link_type: 'asset',
            asset_id: Number(link.target),
            allocation_pct: Number(link.allocation_pct),
          }
        : {
            link_type: 'category',
            category: link.target as AssetCategory,
            allocation_pct: Number(link.allocation_pct),
          },
    );
    const body = {
      name: draft.name.trim(),
      target_amount_paise: amount,
      target_date: draft.target_date || null,
      owner: draft.owner || null,
      status: draft.status,
      notes: draft.notes.trim() || null,
      links,
    } satisfies GoalCreateInput;
    const editing = Boolean(draft.id);
    setBusy(true);
    setFieldErrors({});
    setServerError(null);
    try {
      if (draft.id) await api.updateGoal(draft.id, body);
      else await api.createGoal(body);
      setDraft(null);
      setNotice(editing ? 'Goal updated.' : 'Goal added.');
      reloadAll();
    } catch (err) {
      setServerError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function removeGoal() {
    if (!removeTarget) return;
    const removedId = removeTarget.id;
    setBusy(true);
    setActionError(null);
    try {
      await api.deleteGoal(removedId);
      pendingFocusAfterRemoveRef.current = removedId;
      setRemoveTarget(null);
      setNotice('Goal removed.');
      reloadAll();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const rows = result?.items ?? [];
  const isHouseholdScope = scope.owner === null && scope.viewId === null;
  const memberSummary = useMemo(
    () => (isHouseholdScope ? summarizeGoalsByMember(rows) : []),
    [isHouseholdScope, rows],
  );
  const showMemberSummary = isHouseholdScope && memberSummary.length >= 2;
  const summaryUnavailable = !summary && Boolean(summaryError);
  const summaryHint = summaryUnavailable ? 'Not available' : 'Loading…';
  const remainingTone: 'blue' | 'amber' | 'green' = !summary
    ? 'blue'
    : summary.total_remaining_paise > 0
      ? 'amber'
      : 'green';
  const activeGoalCount = summary?.active_goal_count ?? 0;

  return (
    <div className="page goals-page">
      <PageHead
        title="Goals"
        sub={`${scope.label} · ${activeGoalCount} active goals`}
        actions={
          <button ref={addRef} className="btn" type="button" onClick={openCreate}>
            <IconPlus size={16} /> Add goal
          </button>
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && !draft && <ErrorBlock message={actionError} />}

      {removeTarget && (
        <ConfirmPanel
          title="Remove this goal?"
          onCancel={() => setRemoveTarget(null)}
          busy={busy}
        >
          <p className="panel-intro">
            Remove <strong>{removeTarget.name}</strong> and its funding links? This cannot be
            undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy}
              onClick={() => void removeGoal()}
            >
              {busy ? 'Removing…' : 'Remove goal'}
            </button>
            <button
              type="button"
              className="btn-quiet"
              disabled={busy}
              onClick={() => setRemoveTarget(null)}
            >
              Cancel
            </button>
          </div>
        </ConfirmPanel>
      )}

      {!result && loading ? (
        <Loading label="Loading goals…" />
      ) : !result && error ? (
        <ErrorBlock message={error} onRetry={reloadAll} />
      ) : result ? (
        <>
          <div
            className="summary-cards summary-cards-4 goal-summary"
            role="group"
            aria-label="Goal summary"
          >
            <StatCard
              label="Target corpus"
              value={summary ? formatInrSummary(summary.total_target_paise) : '…'}
              hint={
                summary
                  ? `${summary.active_goal_count} active ${
                      summary.active_goal_count === 1 ? 'goal' : 'goals'
                    }`
                  : summaryHint
              }
              icon={<IconPiggyBank size={20} />}
            />
            <StatCard
              label="Funded"
              value={summary ? formatInrSummary(summary.total_current_paise) : '…'}
              hint={
                summary
                  ? `${(summary.funded_pct ?? 0).toFixed(1)}% of target`
                  : summaryHint
              }
              icon={<IconCoins size={20} />}
              tone="green"
            />
            <StatCard
              label="Remaining gap"
              value={summary ? formatInrSummary(summary.total_remaining_paise) : '…'}
              hint={
                summary
                  ? summary.total_remaining_paise > 0
                    ? 'Across active goals'
                    : 'All targets funded'
                  : summaryHint
              }
              icon={<IconCoins size={20} />}
              tone={remainingTone}
            />
            <StatCard
              label="Required / month"
              value={summary ? formatInrSummary(summary.total_required_monthly_paise) : '…'}
              hint={summary ? 'Simple monthly pace' : summaryHint}
              icon={<IconCoins size={20} />}
              tone="blue"
            />
          </div>

          <section
            className="card goal-runway-card"
            aria-labelledby="goal-runway-heading"
          >
            <div className="goal-runway-head">
              <div className="goal-runway-title-wrap">
                <h2 id="goal-runway-heading" className="goal-runway-title">
                  Emergency fund runway
                </h2>
                <span className={`status-pill ${runwayStatusMeta.cls}`}>
                  {runwayStatusMeta.label}
                </span>
              </div>
              <p className="goal-runway-value fig">
                {emergencyRunway.months !== null
                  ? `${emergencyRunway.months.toFixed(1)} ${
                      emergencyRunway.months === 1 ? 'month' : 'months'
                    }`
                  : 'Add expenses'}
              </p>
            </div>
            <p className="muted small goal-runway-hint">
              {emergencyRunway.months !== null
                ? `Liquid assets (${formatInrSummary(liquidAssetsPaise)}) divided by average monthly expenses (${formatInrSummary(emergencyRunway.avgMonthlyExpensePaise)}) over the last 6 months.`
                : `Active cash, bank, FD, and RD assets total ${formatInrSummary(liquidAssetsPaise)}. Record expenses to estimate how many months they cover.`}
            </p>
          </section>

          <div className="goal-filters">
            <Tabs
              label="Goal status"
              value={status}
              options={STATUS_OPTIONS}
              onChange={(value) => {
                setActionError(null);
                setStatus(value);
              }}
              variant="pills"
            />
          </div>

          {result.overlapping_asset_ids.length > 0 && (
            <p className="notice notice-warn goal-overlap-notice" role="status">
              Some assets are linked to active goals above their total allocation. Review the
              linked goals to avoid double counting.
            </p>
          )}

          {showMemberSummary && (
            <section className="card goal-member-card" aria-labelledby="goal-member-heading">
              <div className="goal-member-head">
                <h2 id="goal-member-heading" className="goal-member-title">
                  By member
                </h2>
                <span className="muted small">Select a member to filter goals</span>
              </div>
              <ul className="goal-member-list" aria-label="Goal progress by member">
                {memberSummary.map((item) => {
                  const pctText = `${(Number.isFinite(item.progressPct) ? item.progressPct : 0).toFixed(1)}%`;
                  const countText = `${item.goalCount} ${item.goalCount === 1 ? 'goal' : 'goals'}`;
                  const inner = (
                    <>
                      <span className="goal-member-name">
                        <span className="strong">{item.label}</span>
                        <span className="muted small">{countText}</span>
                      </span>
                      <span className="goal-member-bar-wrap">
                        <span
                          className="meter goal-member-meter"
                          role="progressbar"
                          aria-label={`${item.label} goals funding progress`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={item.barValue}
                          aria-valuetext={`${pctText} funded`}
                        >
                          <i style={{ width: `${item.barValue}%` }} />
                        </span>
                      </span>
                      <span className="goal-member-amounts fig">
                        <strong>
                          <Money value={formatInrSummary(item.currentPaise)} />
                        </strong>{' '}
                        <span className="muted">
                          / <Money value={formatInrSummary(item.targetPaise)} />
                        </span>
                      </span>
                      <span className="goal-member-pct fig">{pctText}</span>
                    </>
                  );
                  return (
                    <li key={item.key}>
                      {item.owner ? (
                        <button
                          type="button"
                          className="goal-member-row goal-member-row-btn"
                          onClick={() => scope.setOwner(item.owner)}
                        >
                          {inner}
                        </button>
                      ) : (
                        <div className="goal-member-row">{inner}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {loading ? (
            <Loading label="Loading goals…" />
          ) : error ? (
            <ErrorBlock message={error} onRetry={reloadAll} />
          ) : rows.length === 0 ? (
            <div className="card empty-card">
              <EmptyState
                title={status === 'active' ? 'No active goals yet' : `No ${status} goals`}
                action={
                  status === 'active' ? { label: 'Add goal', onClick: openCreate } : undefined
                }
                secondaryAction={
                  status !== 'active'
                    ? { label: 'Show active goals', onClick: () => setStatus('active') }
                    : undefined
                }
              >
                {status === 'active'
                  ? 'Create a goal and link the assets that are funding it.'
                  : 'No goals in this status for the current scope. Show active goals to see current targets.'}
              </EmptyState>
            </div>
          ) : (
            <ul className="goal-list" aria-label="Goals">
              {rows.map((goal) => {
                const remaining = goalRemainingView(goal);
                const pace = goalPaceView(goal);
                const timeLeft = goalTimeLeftView(goal);
                const barValue = goalProgressBarValue(goal);
                const pctLabel = goalProgressPctLabel(goal);
                return (
                  <li key={goal.id}>
                    <article
                      className="goal-card"
                      data-status={goal.status}
                      aria-labelledby={`goal-name-${goal.id}`}
                    >
                      <div className="goal-card-head">
                        <div className="goal-card-title">
                          <h2
                            id={`goal-name-${goal.id}`}
                            className="serif goal-card-name"
                          >
                            {goal.name}
                          </h2>
                          <div className="goal-meta">
                            <span className="goal-meta-item">
                              <IconUsers size={14} />
                              {goal.owner || 'Shared household'}
                            </span>
                            <span className="goal-meta-item">
                              <IconCalendar size={14} />
                              {goal.target_date
                                ? `Target ${formatShortDate(goal.target_date)}`
                                : 'No target date'}
                            </span>
                            <span className={`status-pill ${goalStatusClass(goal.status)}`}>
                              {goalStatusLabel(goal.status)}
                            </span>
                            {goal.past_due && (
                              <span className="status-pill status-overdue">Past due</span>
                            )}
                          </div>
                        </div>
                        <div className="goal-card-actions">
                          <button
                            type="button"
                            className="goal-icon-btn"
                            aria-label={`Edit ${goal.name}`}
                            onClick={() => openEdit(goal)}
                          >
                            <IconEdit size={18} />
                          </button>
                          <button
                            type="button"
                            className="goal-icon-btn goal-icon-btn-danger"
                            aria-label={`Remove ${goal.name}`}
                            onClick={() => {
                              setActionError(null);
                              setRemoveTarget(goal);
                            }}
                          >
                            <IconTrash size={18} />
                          </button>
                        </div>
                      </div>

                      <div>
                        <div className="goal-progress-head">
                          <div className="goal-amounts fig">
                            <strong>
                              <Money value={formatInrSummary(goal.current_paise)} />
                            </strong>{' '}
                            <span className="muted">
                              of <Money value={formatInrSummary(goal.target_amount_paise)} />
                            </span>
                          </div>
                          <div className="goal-progress-pct">{pctLabel}</div>
                        </div>
                        <div
                          className="meter goal-progress"
                          role="progressbar"
                          aria-label={`${goal.name} funding progress`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={barValue}
                          aria-valuetext={pctLabel}
                        >
                          <i style={{ width: `${barValue}%` }} />
                        </div>
                      </div>

                      <dl className="goal-metrics">
                        <div className="goal-metric">
                          <dt>Remaining</dt>
                          <dd className={remaining.tone === 'default' ? undefined : 'is-positive'}>
                            <Money value={remaining.text} />
                          </dd>
                        </div>
                        <div className="goal-metric">
                          <dt>Required / month</dt>
                          <dd className={pace.tone === 'default' ? undefined : 'is-muted'}>
                            <Money value={pace.text} />
                          </dd>
                        </div>
                        <div className="goal-metric">
                          <dt>Time left</dt>
                          <dd className={timeLeft.tone === 'default' ? undefined : `is-${timeLeft.tone}`}>
                            {timeLeft.text}
                          </dd>
                        </div>
                      </dl>

                      <div className="goal-links">
                        <span className="goal-links-label">Funded by</span>
                        {goal.links.length > 0 ? (
                          <ul className="goal-link-chips">
                            {goal.links.map((link) => (
                              <li className="goal-link-chip" key={link.id}>
                                <span className="goal-link-chip-name">
                                  {goalLinkLabel(link, assetsById)}
                                </span>
                                <span className="goal-link-chip-pct fig">
                                  {link.allocation_pct}%
                                </span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <span className="goal-links-empty">
                            Not linked to any assets yet
                          </span>
                        )}
                      </div>
                    </article>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      ) : null}

      <FormSheet
        open={draft !== null}
        title={draft?.id ? 'Edit goal' : 'Add goal'}
        onClose={() => !busy && setDraft(null)}
        onSubmit={saveGoal}
        busy={busy}
        submitLabel={draft?.id ? 'Save changes' : 'Add goal'}
        busyLabel={draft?.id ? 'Saving…' : 'Adding…'}
        errorSummary={<FormErrorSummary errors={fieldErrors} serverError={serverError} />}
        className="goal-form"
        returnFocusRef={addRef}
      >
        {draft && (
          <>
            <div className="form-grid">
              <Field
                label="Name"
                htmlFor="goal-name"
                error={fieldErrors.name}
                className="span-2"
              >
                <input
                  id="goal-name"
                  className="input"
                  maxLength={120}
                  value={draft.name}
                  onChange={(event) => {
                    setDraft({ ...draft, name: event.target.value });
                    clearFieldError('name');
                  }}
                  {...invalidFieldProps('goal-name', fieldErrors.name)}
                />
              </Field>
              <Field
                label="Target amount (₹)"
                htmlFor="goal-target"
                error={fieldErrors.target}
              >
                <input
                  id="goal-target"
                  className="input"
                  inputMode="decimal"
                  value={draft.target}
                  onChange={(event) => {
                    setDraft({ ...draft, target: event.target.value });
                    clearFieldError('target');
                  }}
                  {...invalidFieldProps('goal-target', fieldErrors.target)}
                />
              </Field>
              <Field label="Target date" htmlFor="goal-date">
                <input
                  id="goal-date"
                  className="input"
                  type="date"
                  value={draft.target_date}
                  onChange={(event) => setDraft({ ...draft, target_date: event.target.value })}
                />
              </Field>
              <Field label="Owner" htmlFor="goal-owner">
                <select
                  id="goal-owner"
                  className="input"
                  value={draft.owner}
                  onChange={(event) => setDraft({ ...draft, owner: event.target.value })}
                >
                  <option value="">Shared household</option>
                  {draft.owner &&
                    !scope.owners.some(
                      (owner) => owner.active && owner.name === draft.owner,
                    ) && <option value={draft.owner}>{draft.owner} (inactive)</option>}
                  {scope.owners
                    .filter((owner) => owner.active)
                    .map((owner) => (
                      <option key={owner.id} value={owner.name}>
                        {owner.name}
                      </option>
                    ))}
                </select>
              </Field>
              <Field label="Status" htmlFor="goal-status">
                <select
                  id="goal-status"
                  className="input"
                  value={draft.status}
                  onChange={(event) =>
                    setDraft({ ...draft, status: event.target.value as GoalStatus })
                  }
                >
                  {STATUS_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Notes" htmlFor="goal-notes" className="span-2">
                <textarea
                  id="goal-notes"
                  className="input"
                  rows={3}
                  maxLength={500}
                  value={draft.notes}
                  onChange={(event) => setDraft({ ...draft, notes: event.target.value })}
                />
              </Field>
            </div>

            <section className="goal-links-section" aria-labelledby="goal-links-title">
              <div className="goal-links-head">
                <div className="goal-links-heading">
                  <h3 id="goal-links-title" className="serif goal-links-title">
                    Funding links
                  </h3>
                  <p className="goal-links-hint">
                    {activeAssets.length === 0
                      ? 'Add an active asset first to create a funding link.'
                      : 'Choose assets or categories and the share that counts toward this goal.'}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-quiet btn-sm goal-add-link"
                  disabled={activeAssets.length === 0}
                  onClick={() => {
                    setServerError(null);
                    addLink();
                  }}
                >
                  <IconPlus size={16} /> Add link
                </button>
              </div>

              {draft.links.length === 0 ? (
                <p className="goal-link-empty-state">
                  No funding links yet. Add an asset or category to track progress for this goal.
                </p>
              ) : (
                <div className="goal-link-list">
                  {draft.links.map((link, index) => (
                    <div className="goal-link-row" key={index}>
                      <Field label="Type" htmlFor={`goal-link-type-${index}`}>
                        <select
                          id={`goal-link-type-${index}`}
                          className="input"
                          value={link.link_type}
                          onChange={(event) =>
                            updateLink(index, {
                              link_type: event.target.value as GoalDraftLink['link_type'],
                            })
                          }
                        >
                          <option value="asset">Asset</option>
                          <option value="category">Category</option>
                        </select>
                      </Field>
                      <Field
                        label={link.link_type === 'asset' ? 'Asset' : 'Category'}
                        htmlFor={`goal-link-target-${index}`}
                        error={fieldErrors[`link-${index}-target`]}
                      >
                        <select
                          id={`goal-link-target-${index}`}
                          className="input"
                          value={link.target}
                          onChange={(event) =>
                            updateLink(index, { target: event.target.value })
                          }
                          {...invalidFieldProps(
                            `goal-link-target-${index}`,
                            fieldErrors[`link-${index}-target`],
                          )}
                        >
                          <option value="">Choose…</option>
                          {link.link_type === 'asset'
                            ? activeAssets.map((asset: Asset) => (
                                <option key={asset.id} value={asset.id}>
                                  {asset.name}
                                </option>
                              ))
                            : categories.map((category) => (
                                <option key={category} value={category}>
                                  {categoryLabel(category)}
                                </option>
                              ))}
                        </select>
                      </Field>
                      <Field
                        label="Allocation %"
                        htmlFor={`goal-link-pct-${index}`}
                        error={fieldErrors[`link-${index}-pct`]}
                      >
                        <input
                          id={`goal-link-pct-${index}`}
                          className="input"
                          type="number"
                          min="1"
                          max="100"
                          step="1"
                          inputMode="numeric"
                          value={link.allocation_pct}
                          onChange={(event) =>
                            updateLink(index, { allocation_pct: event.target.value })
                          }
                          {...invalidFieldProps(
                            `goal-link-pct-${index}`,
                            fieldErrors[`link-${index}-pct`],
                          )}
                        />
                      </Field>
                      <button
                        type="button"
                        className="goal-icon-btn goal-icon-btn-danger goal-link-remove"
                        aria-label={`Remove funding link ${index + 1}`}
                        onClick={() => removeLink(index)}
                      >
                        <IconTrash size={18} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
      </FormSheet>
    </div>
  );
}
