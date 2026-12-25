import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type Asset,
  type AssetCategory,
  type AssetCreateInput,
  type AssetStatusFilter,
  type CustomView,
  type MetalRates,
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
import { MetalFields } from '../components/MetalFields';
import { formatDate, formatInr, formatRateValue, rupeesToPaise } from '../format';
import {
  ASSET_CATEGORIES,
  categoryLabel,
  isInvestmentLedgerCategory,
  purityLabel,
  purityOptions,
  statusLabel,
} from '../labels';
import { metalRateForPurity, metalValuePaise, parsePositiveNumber } from '../metals';
import { useOwnerFilter } from '../ownerFilter';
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

function assetsSubtitle(
  count: number | undefined,
  status: AssetStatusFilter,
  owner: string | null,
  category: AssetCategory | 'all',
  view: CustomView | null,
): string | undefined {
  if (count === undefined) return undefined;
  const countLabel =
    status === 'all'
      ? `${count} ${count === 1 ? 'asset' : 'assets'} in total`
      : `${count} ${status} ${count === 1 ? 'asset' : 'assets'}`;
  const parts = [category === 'all' ? null : categoryLabel(category), countLabel];
  if (owner) parts.push(`${owner}'s share`);
  if (view) parts.push(`${view.name} (${view.members.join(' + ')})`);
  return parts.filter(Boolean).join(' · ');
}

export default function AssetsPage() {
  const { owner, view, viewId, defaultOwnerName } = useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const [params, setParams] = useSearchParams();
  const [status, setStatus] = useState<AssetStatusFilter>('active');
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const categoryParam = params.get('category');
  const categoryFilter: AssetCategory | 'all' = ASSET_CATEGORIES.some(
    (option) => option.value === categoryParam,
  )
    ? (categoryParam as AssetCategory)
    : 'all';
  const { data: assets, loading, error, reload } = useApi(
    () =>
      api.listAssets(
        status,
        ownerParam,
        categoryFilter === 'all' ? undefined : categoryFilter,
        viewParam,
      ),
    [status, ownerParam, categoryFilter, viewParam, viewKey],
  );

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
    if (categoryFilter !== 'all' && asset.category !== categoryFilter) {
      // The new asset is outside the current type filter; show it by clearing the filter.
      const next = new URLSearchParams(params);
      next.delete('category');
      next.delete('new');
      setParams(next, { replace: true });
    } else if (status !== 'active') {
      setStatus('active');
    } else {
      reload();
    }
  }

  function changeCategory(value: string) {
    const next = new URLSearchParams(params);
    if (value === 'all') next.delete('category');
    else next.set('category', value);
    setParams(next, { replace: true });
    setNotice(null);
  }

  const empty = EMPTY_COPY[status];
  const emptyTitle =
    categoryFilter === 'all'
      ? empty.title
      : `No ${status === 'all' ? '' : `${status} `}assets in ${categoryLabel(categoryFilter)}`;
  const emptyBody =
    categoryFilter === 'all'
      ? empty.body
      : `No assets in ${categoryLabel(categoryFilter)} match this filter. Choose All types to see everything.`;
  const totalValue = (assets ?? []).reduce((sum, asset) => sum + asset.current_value_paise, 0);
  const totalInvested = (assets ?? []).reduce((sum, asset) => sum + asset.invested_paise, 0);

  return (
    <div className="page">
      <PageHead
        title="Assets"
        sub={assetsSubtitle(assets?.length, status, owner, categoryFilter, view)}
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

      {showForm && (
        <AddAssetForm
          defaultOwner={defaultOwnerName}
          defaultCategory={categoryFilter === 'all' ? 'business' : categoryFilter}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      <section className="section section-list">
        <div className="filter-row">
          <Tabs
            label="Asset status"
            value={status}
            options={STATUS_TABS}
            onChange={(value) => {
              setStatus(value);
              setNotice(null);
            }}
          />
          <label className="type-filter">
            <span className="field-label">Asset type</span>
            <select
              id="asset-type-filter"
              className="input"
              value={categoryFilter}
              onChange={(event) => changeCategory(event.target.value)}
              aria-label="Filter assets by type"
            >
              <option value="all">All types</option>
              {ASSET_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>

        {loading ? (
          <Loading label="Loading assets…" />
        ) : error ? (
          <ErrorBlock message={error} onRetry={reload} />
        ) : assets ? (
          <div className="stat-strip stat-strip-3 section-stats">
            <div className="stat">
              <div className="stat-fig serif fig">{formatInr(totalValue)}</div>
              <p className="stat-caption muted">
                {categoryFilter === 'all'
                  ? 'total value'
                  : `${categoryLabel(categoryFilter).toLowerCase()} value`}
                {owner ? ` · ${owner}'s share` : view ? ` · ${view.name}` : ''}
              </p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{formatInr(totalInvested)}</div>
              <p className="stat-caption muted">
                invested{categoryFilter === 'all' ? ' in total' : ''}
              </p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{assets.length}</div>
              <p className="stat-caption muted">
                {status === 'all'
                  ? 'assets in total'
                  : `${status} ${assets.length === 1 ? 'asset' : 'assets'}`}
              </p>
            </div>
          </div>
        ) : null}

        {loading ? null : error ? null : assets && assets.length === 0 ? (
          <EmptyState title={emptyTitle}>{emptyBody}</EmptyState>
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
  defaultOwner,
  defaultCategory,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  defaultCategory: AssetCategory;
  onCreated: (asset: Asset) => void;
  onCancel: () => void;
}) {
  const [category, setCategory] = useState<AssetCategory>(defaultCategory);
  const [name, setName] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [invested, setInvested] = useState('');
  const [current, setCurrent] = useState('');
  const [registration, setRegistration] = useState('');
  const [brokerage, setBrokerage] = useState('');
  const [area, setArea] = useState('');
  const [grams, setGrams] = useState('');
  const [purity, setPurity] = useState('999');
  const [acquiredOn, setAcquiredOn] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: owners } = useApi(() => api.listOwners(), []);
  const { data: metalRates } = useApi<MetalRates | null>(async () => {
    try {
      return await api.latestMetalRates();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }, []);
  const isRealEstate = category === 'real_estate';
  const isBusiness = category === 'business';
  const isMetal = category === 'gold' || category === 'silver';
  const isInvestment = isInvestmentLedgerCategory(category);
  const isCash = category === 'cash';

  useEffect(() => {
    if (isMetal && !purityOptions(category).some((option) => option.value === purity)) {
      setPurity('999');
    }
  }, [category, isMetal, purity]);

  const gramsValue = parsePositiveNumber(grams);
  const selectedRate = isMetal ? metalRateForPurity(metalRates, category, purity) : null;
  const metalPreviewPaise =
    isMetal && gramsValue !== null && selectedRate !== null
      ? metalValuePaise(gramsValue, selectedRate)
      : null;

  // Live total cost for real estate: property price + registration charges + brokerage.
  const parsedBase = invested.trim() === '' ? null : rupeesToPaise(invested);
  const parsedRegistration = registration.trim() === '' ? 0 : rupeesToPaise(registration);
  const parsedBrokerage = brokerage.trim() === '' ? 0 : rupeesToPaise(brokerage);
  const totalCostPaise =
    parsedBase !== null &&
    parsedBase >= 0 &&
    parsedRegistration !== null &&
    parsedRegistration >= 0 &&
    parsedBrokerage !== null &&
    parsedBrokerage >= 0
      ? parsedBase + parsedRegistration + parsedBrokerage
      : null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the asset.');
      return;
    }
    const investedPaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
    if (investedPaise === null || investedPaise < (isRealEstate || isMetal ? 1 : 0)) {
      setError(
        isRealEstate
          ? 'Enter the property price in rupees, for example 4500000.'
          : isMetal
            ? 'Enter the purchase price in rupees, for example 84000.'
            : isBusiness
              ? 'Enter the opening investment in rupees, for example 1000000.'
              : isInvestment
                ? 'Enter the opening contribution in rupees, for example 50000.'
                : isCash
                  ? 'Enter the cash balance in rupees, for example 5000.'
                  : 'Enter the invested amount in rupees, for example 500000.',
      );
      return;
    }

    let totalInvestedPaise = investedPaise;
    const details: Record<string, unknown> = {};
    if (isRealEstate) {
      if (parsedRegistration === null || parsedRegistration < 0) {
        setError('Enter registration charges in rupees, or leave the field blank.');
        return;
      }
      if (parsedBrokerage === null || parsedBrokerage < 0) {
        setError('Enter brokerage in rupees, or leave the field blank.');
        return;
      }
      let areaValue: number | null = null;
      if (area.trim() !== '') {
        if (!/^\d+(\.\d+)?$/.test(area.trim()) || Number(area.trim()) <= 0) {
          setError('Enter the area in sq.ft as a positive number, or leave it blank.');
          return;
        }
        areaValue = Number(area.trim());
      }
      totalInvestedPaise = investedPaise + parsedRegistration + parsedBrokerage;
      details.base_price_paise = investedPaise;
      details.registration_paise = parsedRegistration;
      details.brokerage_paise = parsedBrokerage;
      if (areaValue !== null) details.area_sqft = areaValue;
    } else if (isMetal) {
      if (gramsValue === null) {
        setError('Enter the weight in grams as a positive number, for example 10.');
        return;
      }
      if (!purityOptions(category).some((option) => option.value === purity)) {
        setError('Choose a purity for this metal.');
        return;
      }
      details.grams = gramsValue;
      details.purity = purity;
    }

    // Business value comes from its capital ledger, never from a manual current value.
    const currentPaise = isBusiness
      ? totalInvestedPaise
      : current.trim() === ''
        ? totalInvestedPaise
        : rupeesToPaise(current);
    if (currentPaise === null || currentPaise < 0) {
      setError('Enter the current value in rupees, for example 650000.');
      return;
    }

    const body: AssetCreateInput = {
      category,
      name: trimmedName,
      invested_paise: totalInvestedPaise,
    };
    if (!isBusiness) body.current_value_paise = currentPaise;
    if (owner) body.owner_allocations = { [owner]: 100 };
    if (isRealEstate || isMetal) body.details = details;
    if (isMetal) body.current_value_paise = metalPreviewPaise ?? totalInvestedPaise;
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
        Record something the household owns. For gold and silver, enter grams and purity and the
        ledger values it from the latest metal rates. For real estate, add registration charges and
        brokerage and the total cost is worked out for you. For a business, the opening investment
        is the first ledger entry — add more capital, profit and withdrawals from its capital
        account. For NPS, EPF, stocks and mutual funds, the opening amount starts an investment
        account where you can log monthly investments, redemptions and value updates.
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
          {isMetal && (
            <MetalFields
              category={category}
              grams={grams}
              onGramsChange={setGrams}
              purity={purity}
              onPurityChange={setPurity}
              idPrefix="asset-metal"
            />
          )}
          <Field
            label={
              isRealEstate
                ? 'Property price (₹)'
                : isMetal
                  ? 'Purchase price (₹)'
                  : isBusiness
                    ? 'Opening investment (₹)'
                    : isInvestment
                      ? 'Opening contribution (₹)'
                      : isCash
                        ? 'Cash balance (₹)'
                        : 'Invested amount (₹)'
            }
            htmlFor="asset-invested"
            hint={
              isRealEstate
                ? 'Base purchase price, before registration and brokerage.'
                : isMetal
                  ? 'What you paid for this gold or silver.'
                  : isBusiness
                    ? 'First capital you put into this business. Add more later on the business page.'
                    : isInvestment
                      ? 'First amount put in. Add monthly investments, redemptions and value updates on its investment page.'
                      : isCash
                        ? 'Cash on hand right now. Update it by editing the asset.'
                        : 'What it cost, including purchase costs.'
            }
          >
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
          {!isMetal && !isBusiness && !isCash && (
            <Field
              label="Current value (₹)"
              htmlFor="asset-current"
              hint={
                isRealEstate
                  ? 'Leave blank to use the total cost.'
                  : isInvestment
                    ? 'Optional. Leave blank to equal the opening amount; a different amount is recorded as an opening value update.'
                    : 'Leave blank to use the invested amount.'
              }
            >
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
          )}
          {isRealEstate && (
            <>
              <Field label="Area (sq.ft)" htmlFor="asset-area-sqft" hint="Optional.">
                <input
                  id="asset-area-sqft"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={area}
                  onChange={(event) => setArea(event.target.value)}
                  placeholder="e.g. 1200"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="Registration charges (₹)"
                htmlFor="asset-registration"
                hint="Optional. Added to the total cost."
              >
                <input
                  id="asset-registration"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={registration}
                  onChange={(event) => setRegistration(event.target.value)}
                  placeholder="e.g. 150000"
                  autoComplete="off"
                />
              </Field>
              <Field
                label="Brokerage (₹)"
                htmlFor="asset-brokerage"
                hint="Optional. Added to the total cost."
              >
                <input
                  id="asset-brokerage"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={brokerage}
                  onChange={(event) => setBrokerage(event.target.value)}
                  placeholder="e.g. 50000"
                  autoComplete="off"
                />
              </Field>
            </>
          )}
          {!isCash && (
            <Field
              label={isBusiness || isInvestment ? 'Opening investment date' : 'Acquired on'}
              htmlFor="asset-acquired"
              hint={isBusiness || isInvestment ? 'Optional. Defaults to today.' : 'Optional.'}
            >
              <input
                id="asset-acquired"
                className="input"
                type="date"
                value={acquiredOn}
                onChange={(event) => setAcquiredOn(event.target.value)}
              />
            </Field>
          )}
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
        {isMetal && (
          <p className="hint form-hint">
            {metalPreviewPaise !== null && selectedRate !== null ? (
              <>
                <strong>Current value: {formatInr(metalPreviewPaise)}</strong> ({grams} g ×{' '}
                {formatRateValue(selectedRate)}/g, {purityLabel(category, purity)}). Updates
                automatically with the daily metal rates.
              </>
            ) : (
              <>
                Set metal rates in Settings (or refresh them) to value this holding automatically.
                The purchase price is used until a rate is available.
              </>
            )}
          </p>
        )}
        {isRealEstate && (
          <p className="hint form-hint">
            <strong>Total cost: {totalCostPaise !== null ? formatInr(totalCostPaise) : '—'}</strong>{' '}
            (property price + registration charges + brokerage)
          </p>
        )}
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
