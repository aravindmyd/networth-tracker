import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api, errorMessage, type Asset, type AssetCategory, type Goal, type GoalCreateInput, type GoalLinkIn, type GoalStatus } from '../api';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { FormSheet } from '../components/FormSheet';
import { IconCoins, IconEdit, IconPiggyBank, IconPlus, IconTrash } from '../components/icons';
import { EmptyState, ErrorBlock, Field, Loading, Notice, PageHead, StatCard, Tabs } from '../components/ui';
import { formatInr, formatInrSummary, paiseToRupeesInput, rupeesToPaise } from '../format';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';

type DraftLink = { link_type: 'asset' | 'category'; target: string; allocation_pct: string };
type Draft = {
  id?: number;
  name: string;
  target: string;
  target_date: string;
  owner: string;
  status: GoalStatus;
  notes: string;
  links: DraftLink[];
};

const STATUS_OPTIONS = [
  { value: 'active', label: 'Active' },
  { value: 'achieved', label: 'Achieved' },
  { value: 'paused', label: 'Paused' },
  { value: 'archived', label: 'Archived' },
] satisfies { value: GoalStatus; label: string }[];

const emptyDraft = (): Draft => ({
  name: '', target: '', target_date: '', owner: '', status: 'active', notes: '', links: [],
});

function draftFromGoal(goal: Goal): Draft {
  return {
    id: goal.id,
    name: goal.name,
    target: paiseToRupeesInput(goal.target_amount_paise),
    target_date: goal.target_date ?? '',
    owner: goal.owner ?? '',
    status: goal.status as GoalStatus,
    notes: goal.notes ?? '',
    links: goal.links.map((link) => ({
      link_type: link.link_type as DraftLink['link_type'],
      target: link.link_type === 'asset' ? String(link.asset_id) : (link.category ?? ''),
      allocation_pct: String(link.allocation_pct),
    })),
  };
}

export default function GoalsPage() {
  const scope = useOwnerFilter();
  const [searchParams, setSearchParams] = useSearchParams();
  const [status, setStatus] = useState<GoalStatus>('active');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [removeTarget, setRemoveTarget] = useState<Goal | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const { data: result, loading, error, reload } = useApi(
    () => api.listGoals(status, scope.owner, scope.viewId),
    [status, scope.owner, scope.viewId],
  );
  const { data: summary, reload: reloadSummary } = useApi(
    () => api.goalsSummary(scope.owner, scope.viewId),
    [scope.owner, scope.viewId],
  );
  const { data: assets } = useApi(() => api.listAssets('active'), []);
  const activeAssets = assets ?? [];
  const categories = useMemo(
    () => [...new Set(activeAssets.map((asset) => asset.category))].sort(),
    [activeAssets],
  );

  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    setActionError(null);
    setDraft({ ...emptyDraft(), owner: scope.defaultOwnerName || '' });
    const next = new URLSearchParams(searchParams);
    next.delete('new');
    setSearchParams(next, { replace: true });
  }, [scope.defaultOwnerName, searchParams, setSearchParams]);

  function openCreate() {
    setActionError(null);
    setDraft({ ...emptyDraft(), owner: scope.defaultOwnerName || '' });
  }

  function openEdit(goal: Goal) {
    setActionError(null);
    setDraft(draftFromGoal(goal));
  }

  function updateLink(index: number, patch: Partial<DraftLink>) {
    setDraft((current) => current && ({
      ...current,
      links: current.links.map((link, i) => i === index
        ? { ...link, ...patch, ...(patch.link_type ? { target: '' } : {}) }
        : link),
    }));
  }

  async function saveGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    const amount = rupeesToPaise(draft.target);
    if (!draft.name.trim() || amount === null || amount <= 0) {
      setActionError('Enter a name and a target amount greater than zero.');
      return;
    }
    if (draft.links.some((link) => !link.target || Number(link.allocation_pct) < 1 || Number(link.allocation_pct) > 100)) {
      setActionError('Choose every funding link and enter an allocation from 1 to 100%.');
      return;
    }
    const links: GoalLinkIn[] = draft.links.map((link) => link.link_type === 'asset'
      ? { link_type: 'asset', asset_id: Number(link.target), allocation_pct: Number(link.allocation_pct) }
      : { link_type: 'category', category: link.target as AssetCategory, allocation_pct: Number(link.allocation_pct) });
    const body = {
      name: draft.name.trim(),
      target_amount_paise: amount,
      target_date: draft.target_date || null,
      owner: draft.owner || null,
      status: draft.status,
      notes: draft.notes.trim() || null,
      links,
    } satisfies GoalCreateInput;
    setBusy(true);
    setActionError(null);
    try {
      if (draft.id) await api.updateGoal(draft.id, body);
      else await api.createGoal(body);
      setDraft(null);
      setNotice(draft.id ? 'Goal updated.' : 'Goal added.');
      reload();
      reloadSummary();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function removeGoal() {
    if (!removeTarget) return;
    setBusy(true);
    setActionError(null);
    try {
      await api.deleteGoal(removeTarget.id);
      setRemoveTarget(null);
      setNotice('Goal removed.');
      reload();
      reloadSummary();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const rows = result?.items ?? [];
  return (
    <div className="page">
      <PageHead
        title="Goals"
        sub={`${scope.label} · ${summary?.active_goal_count ?? 0} active goals`}
        actions={<button ref={addRef} className="btn" type="button" onClick={openCreate}><IconPlus /> Add goal</button>}
      />
      {notice && <Notice>{notice}</Notice>}
      {actionError && !draft && <ErrorBlock message={actionError} />}
      <div className="dash-stats">
        <StatCard label="Target corpus" value={formatInrSummary(summary?.total_target_paise ?? 0)} hint="Active goals" icon={<IconPiggyBank />} />
        <StatCard label="Funded" value={formatInrSummary(summary?.total_current_paise ?? 0)} hint={`${(summary?.funded_pct ?? 0).toFixed(1)}% of target`} icon={<IconCoins />} tone="green" />
        <StatCard label="Remaining gap" value={formatInrSummary(summary?.total_remaining_paise ?? 0)} hint="Across active goals" icon={<IconCoins />} />
        <StatCard label="Required / month" value={formatInrSummary(summary?.total_required_monthly_paise ?? 0)} hint="Simple monthly pace" icon={<IconCoins />} />
      </div>
      <Tabs label="Goal status" value={status} options={STATUS_OPTIONS} onChange={setStatus} variant="pills" />
      {result?.overlapping_asset_ids.length ? (
        <p className="notice notice-warn" role="status">Some assets are linked to active goals above their total allocation. Review the linked goals to avoid double counting.</p>
      ) : null}
      {loading ? <Loading label="Loading goals…" /> : error ? <ErrorBlock message={error} /> : rows.length === 0 ? (
        <EmptyState title={status === 'active' ? 'No active goals yet' : `No ${status} goals`}>
          Create a goal and link the assets that are funding it.
          {status === 'active' && <button type="button" className="btn" onClick={openCreate}><IconPlus /> Add goal</button>}
        </EmptyState>
      ) : (
        <div className="panel-list">
          {rows.map((goal) => (
            <article className="panel goal-card" key={goal.id}>
              <div className="row-between gap-sm">
                <div><h2 className="serif">{goal.name}</h2><p className="muted">{goal.owner || 'Shared household'}{goal.target_date ? ` · Target ${goal.target_date}` : ''}</p></div>
                <div className="row gap-xs"><button className="btn-quiet" type="button" onClick={() => openEdit(goal)} aria-label={`Edit ${goal.name}`}><IconEdit /></button><button className="btn-quiet danger" type="button" onClick={() => { setActionError(null); setRemoveTarget(goal); }} aria-label={`Remove ${goal.name}`}><IconTrash /></button></div>
              </div>
              <div className="row-between gap-sm"><span>{formatInr(goal.current_paise)} / {formatInr(goal.target_amount_paise)}</span><strong>{goal.progress_pct.toFixed(1)}%</strong></div>
              <progress className="goal-progress" max={100} value={Math.min(100, goal.progress_pct)} aria-label={`${goal.name} progress`} />
              <p className="muted">{formatInr(goal.remaining_paise)} remaining{goal.past_due ? ' · Past due' : goal.required_monthly_paise != null ? ` · ${formatInr(goal.required_monthly_paise)} / month` : ''}</p>
              {goal.links.length > 0 && <p className="muted">Linked: {goal.links.map((link) => link.link_type === 'asset' ? activeAssets.find((asset) => asset.id === link.asset_id)?.name ?? 'Asset' : link.category).join(' · ')}</p>}
            </article>
          ))}
        </div>
      )}

      <FormSheet open={draft !== null} title={draft?.id ? 'Edit goal' : 'Add goal'} onClose={() => !busy && setDraft(null)} onSubmit={saveGoal} busy={busy} submitLabel={draft?.id ? 'Save changes' : 'Add goal'} returnFocusRef={addRef}>
        {actionError && <p className="form-error" role="alert">{actionError}</p>}
        {draft && <>
          <Field label="Name" htmlFor="goal-name"><input id="goal-name" className="input" value={draft.name} maxLength={120} onChange={(event) => setDraft({ ...draft, name: event.target.value })} required /></Field>
          <Field label="Target amount" htmlFor="goal-target"><input id="goal-target" className="input" inputMode="decimal" value={draft.target} onChange={(event) => setDraft({ ...draft, target: event.target.value })} required /></Field>
          <Field label="Target date" htmlFor="goal-date"><input id="goal-date" className="input" type="date" value={draft.target_date} onChange={(event) => setDraft({ ...draft, target_date: event.target.value })} /></Field>
          <Field label="Owner" htmlFor="goal-owner"><select id="goal-owner" className="input" value={draft.owner} onChange={(event) => setDraft({ ...draft, owner: event.target.value })}><option value="">Shared household</option>{scope.owners.filter((owner) => owner.active).map((owner) => <option key={owner.id} value={owner.name}>{owner.name}</option>)}</select></Field>
          <Field label="Status" htmlFor="goal-status"><select id="goal-status" className="input" value={draft.status} onChange={(event) => setDraft({ ...draft, status: event.target.value as GoalStatus })}>{STATUS_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></Field>
          <Field label="Notes" htmlFor="goal-notes"><textarea id="goal-notes" className="input" rows={3} maxLength={500} value={draft.notes} onChange={(event) => setDraft({ ...draft, notes: event.target.value })} /></Field>
          <div className="form-section"><div className="row-between"><h3 className="serif">Funding links</h3><button type="button" className="btn-quiet" onClick={() => setDraft({ ...draft, links: [...draft.links, { link_type: 'asset', target: '', allocation_pct: '100' }] })}><IconPlus /> Add link</button></div>
            {draft.links.map((link, index) => <div className="goal-link-row" key={index}>
              <Field label="Link type" htmlFor={`goal-link-type-${index}`}><select id={`goal-link-type-${index}`} className="input" value={link.link_type} onChange={(event) => updateLink(index, { link_type: event.target.value as DraftLink['link_type'] })}><option value="asset">Asset</option><option value="category">Category</option></select></Field>
              <Field label={link.link_type === 'asset' ? 'Asset' : 'Category'} htmlFor={`goal-link-target-${index}`}><select id={`goal-link-target-${index}`} className="input" value={link.target} onChange={(event) => updateLink(index, { target: event.target.value })}><option value="">Choose…</option>{link.link_type === 'asset' ? activeAssets.map((asset: Asset) => <option key={asset.id} value={asset.id}>{asset.name}</option>) : categories.map((category) => <option key={category} value={category}>{category.replaceAll('_', ' ')}</option>)}</select></Field>
              <Field label="Allocation %" htmlFor={`goal-link-pct-${index}`}><input id={`goal-link-pct-${index}`} className="input" type="number" min="1" max="100" value={link.allocation_pct} onChange={(event) => updateLink(index, { allocation_pct: event.target.value })} /></Field>
              <button type="button" className="btn-quiet danger" aria-label="Remove funding link" onClick={() => setDraft({ ...draft, links: draft.links.filter((_, i) => i !== index) })}><IconTrash /></button>
            </div>)}
          </div>
        </>}
      </FormSheet>
      {removeTarget && <ConfirmPanel title="Remove this goal?" onCancel={() => setRemoveTarget(null)} busy={busy}><p>Remove <strong>{removeTarget.name}</strong> and its funding links?</p><div className="row gap-sm"><button className="btn-danger" type="button" disabled={busy} onClick={() => void removeGoal()}>{busy ? 'Removing…' : 'Remove goal'}</button><button className="btn-quiet" type="button" disabled={busy} onClick={() => setRemoveTarget(null)}>Cancel</button></div></ConfirmPanel>}
    </div>
  );
}
