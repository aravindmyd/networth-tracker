import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  errorMessage,
  type Asset,
  type AssetCategory,
  type AssetCreateInput,
  type AssetStatusFilter,
} from '../api';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
  Tabs,
  type TabOption,
} from '../components/ui';
import { formatDate, formatInr, rupeesToPaise } from '../format';
import { ASSET_CATEGORIES, categoryLabel, statusLabel } from '../labels';
import { useApi } from '../useApi';

const STATUS_TABS: TabOption<AssetStatusFilter>[] = [
  { value: 'active', label: 'Active' },
  { value: 'sold', label: 'Sold' },
  { value: 'archived', label: 'Archived' },
  { value: 'all', label: 'All' },
];

const EMPTY_COPY: Record<AssetStatusFilter, { title: string; body: string }> = {
  active: {
    title: 'No active assets yet',
    body: 'Add what the household owns, such as a home, gold or mutual funds, to start the balance sheet.',
  },
  sold: {
    title: 'No sold assets',
    body: 'Assets you sell are kept here with their proceeds and cost basis.',
  },
  archived: {
    title: 'No archived assets',
    body: 'Assets you archive will be kept here.',
  },
  all: {
    title: 'No assets yet',
    body: 'Use Add asset to record what the household owns.',
  },
};

function assetsSubtitle(count: number | undefined, status: AssetStatusFilter): string | undefined {
  if (count === undefined) return undefined;
  if (status === 'all') return `${count} ${count === 1 ? 'asset' : 'assets'} in total`;
  return `${count} ${status} ${count === 1 ? 'asset' : 'assets'}`;
}

export default function AssetsPage() {
  const [params, setParams] = useSearchParams();
  const [status, setStatus] = useState<AssetStatusFilter>('active');
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const { data: assets, loading, error, reload } = useApi(() => api.listAssets(status), [status]);

  // The mobile "Add new" sheet links to this page with ?new=1. Open the form even if the
  // page is already mounted (for example when adding from the Assets tab).
  useEffect(() => {
    if (params.get('new') === '1') {
      setShowForm(true);
      setNotice(null);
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
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function handleCreated(asset: Asset) {
    setShowForm(false);
    clearNewParam();
    setNotice(`${asset.name} added.`);
    if (status !== 'active') {
      setStatus('active');
    } else {
      reload();
    }
  }

  const empty = EMPTY_COPY[status];

  return (
    <div className="page">
      <PageHead
        title="Assets"
        sub={assetsSubtitle(assets?.length, status)}
        actions={
          showForm ? (
            <button type="button" className="btn-quiet" onClick={closeForm}>
              Close form
            </button>
          ) : (
            <button type="button" className="btn" onClick={openForm}>
              Add asset
            </button>
          )
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm && <AddAssetForm onCreated={handleCreated} onCancel={closeForm} />}

      <section className="section section-list">
        <Tabs
          label="Asset status"
          value={status}
          options={STATUS_TABS}
          onChange={(value) => {
            setStatus(value);
            setNotice(null);
          }}
        />

        {loading ? (
          <Loading label="Loading assets…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : assets && assets.length === 0 ? (
          <EmptyState title={empty.title}>{empty.body}</EmptyState>
        ) : assets ? (
          <div className="ledger asset-ledger">
            <div className="ledger-head asset-cols">
              <span>Asset</span>
              <span className="col-lastvalued">Last valued</span>
              <span className="num">Value</span>
            </div>
            {assets.map((asset) => (
              <Link key={asset.id} to={`/assets/${asset.id}`} className="row row-link asset-cols">
                <div className="row-main">
                  <div className="row-title">
                    {asset.name}
                    {asset.status !== 'active' && (
                      <span className="tag tag-gap">{statusLabel(asset.status)}</span>
                    )}
                  </div>
                  <div className="row-meta muted">
                    {categoryLabel(asset.category)}, invested {formatInr(asset.invested_paise)}
                  </div>
                </div>
                <span className="col-lastvalued muted small">
                  {asset.valuation_on ? formatDate(asset.valuation_on) : 'Not valued'}
                </span>
                <span className="num">{formatInr(asset.current_value_paise)}</span>
              </Link>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}

function AddAssetForm({
  onCreated,
  onCancel,
}: {
  onCreated: (asset: Asset) => void;
  onCancel: () => void;
}) {
  const [category, setCategory] = useState<AssetCategory>('business');
  const [name, setName] = useState('');
  const [owner, setOwner] = useState('');
  const [invested, setInvested] = useState('');
  const [current, setCurrent] = useState('');
  const [acquiredOn, setAcquiredOn] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: owners } = useApi(() => api.listOwners(), []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the asset.');
      return;
    }
    const investedPaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
    if (investedPaise === null || investedPaise < 0) {
      setError('Enter the invested amount in rupees, for example 500000.');
      return;
    }
    const currentPaise = current.trim() === '' ? investedPaise : rupeesToPaise(current);
    if (currentPaise === null || currentPaise < 0) {
      setError('Enter the current value in rupees, for example 650000.');
      return;
    }

    const body: AssetCreateInput = {
      category,
      name: trimmedName,
      invested_paise: investedPaise,
      current_value_paise: currentPaise,
    };
    if (owner) body.owner_allocations = { [owner]: 100 };
    if (acquiredOn) body.acquired_on = acquiredOn;
    if (notes.trim()) body.notes = notes.trim();

    setBusy(true);
    setError(null);
    try {
      const created = await api.createAsset(body);
      onCreated(created);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Add asset</h2>
      <p className="panel-intro">
        Record something the household owns. Invested amount is what it cost; current value is
        what it is worth today.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <div className="form-grid">
          <Field label="Category" htmlFor="asset-category">
            <select
              id="asset-category"
              className="input"
              value={category}
              onChange={(event) => setCategory(event.target.value as AssetCategory)}
            >
              {ASSET_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Name" htmlFor="asset-name">
            <input
              id="asset-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Family home"
              autoComplete="off"
            />
          </Field>
          <Field
            label="Owner"
            htmlFor="asset-owner"
            hint="Who owns this asset. Add family members in Settings."
          >
            <select
              id="asset-owner"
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
          <Field label="Invested amount (₹)" htmlFor="asset-invested" hint="What it cost, including purchase costs.">
            <input
              id="asset-invested"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={invested}
              onChange={(event) => setInvested(event.target.value)}
              placeholder="e.g. 500000"
              autoComplete="off"
            />
          </Field>
          <Field label="Current value (₹)" htmlFor="asset-current" hint="Leave blank to use the invested amount.">
            <input
              id="asset-current"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
              placeholder="e.g. 650000"
              autoComplete="off"
            />
          </Field>
          <Field label="Acquired on" htmlFor="asset-acquired" hint="Optional.">
            <input
              id="asset-acquired"
              className="input"
              type="date"
              value={acquiredOn}
              onChange={(event) => setAcquiredOn(event.target.value)}
            />
          </Field>
          <Field label="Notes" htmlFor="asset-notes" className="span-2">
            <textarea
              id="asset-notes"
              className="input textarea"
              rows={2}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Optional"
            />
          </Field>
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding asset…' : 'Add asset'}
          </button>
          <button type="button" className="btn-quiet" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
