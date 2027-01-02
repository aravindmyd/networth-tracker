import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type Asset,
  type AssetCategory,
  type AssetCreateInput,
  type AssetStatusFilter,
  type AssetXirr,
  type MetalRates,
} from '../api';
import { filterAssets, gainLossCard, summarizeAssets, xirrCardView } from '../assetSummary';
import { FormErrorSummary, FormSheet } from '../components/FormSheet';
import { scrollToTop } from '../focus';
import {
  ActionMenu,
  EmptyState,
  ErrorBlock,
  Field,
  Loading,
  Money,
  Notice,
  PageHead,
  StaleValuationBadge,
  StatCard,
  Tabs,
  type MenuAction,
  type TabOption,
} from '../components/ui';
import {
  focusInvalidField,
  invalidFieldProps,
  type FieldErrors,
} from '../formErrors';
import {
  IconBusiness,
  IconChevronRight,
  IconCoins,
  IconEdit,
  IconFileText,
  IconHome,
  IconPlus,
  IconTrendingDown,
  IconTrendingUp,
  IconWallet,
} from '../components/icons';
import { MetalFields } from '../components/MetalFields';
import { JewelleryFields } from '../components/JewelleryFields';
import { DepositFields } from '../components/DepositFields';
import { XirrHint } from '../components/InfoHint';
import { MobileSortControl, SortHeader } from '../components/TableSort';
import {
  ASSET_SORT_OPTIONS,
  DEFAULT_ASSET_SORT,
  defaultAssetSortDirection,
  sortAssets,
  toggleSort,
  type AssetSortKey,
  type AssetSortState,
} from '../sorting';
import {
  addDepositMonths,
  computeDepositSummary,
  DEFAULT_COMPOUNDING_FREQUENCY,
  DEFAULT_PAYOUT_FREQUENCY,
  MAX_DEPOSIT_AMOUNT_PAISE,
  parseDepositRatePct,
  parseIsoDate,
  parseTenureMonths,
  type CompoundingFrequency,
  type DepositCategory,
  type PayoutFrequency,
} from '../deposits';
import {
  currentMonthKolkata,
  formatInr,
  formatInrSummary,
  formatRateValue,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
  todayKolkata,
} from '../format';
import { formatMomComparison, previousMonthBaseline } from '../comparisons';
import {
  ASSET_CATEGORIES,
  ASSET_CLASSES,
  ASSET_GROUPS,
  type AssetClass,
  assetClass,
  assetClassLabel,
  assetGroupForClass,
  categoryLabel,
  defaultAssetClass,
  defaultCategoryForGroup,
  isAssetGroup,
  isInvestmentLedgerCategory,
  jewelleryMetalLabel,
  jewelleryPurity,
  jewelleryQualityLabel,
  jewelleryQualities,
  purityLabel,
  purityOptions,
  statusLabel,
} from '../labels';
import { metalRateForPurity, metalValuePaise, parsePositiveNumber } from '../metals';
import { useOwnerFilter } from '../ownerFilter';
import {
  parseAreaSqft,
  parseRatePaise,
  realEstateValuePaise,
} from '../realEstate';
import {
  formatInrBig,
  formatNavPaiseRupees,
  parseUnitsNavInputs,
  paiseBigToRupeesInput,
} from '../investmentUnits';
import { assetAddCopy } from '../editCopy';
import {
  tableColumnClass,
  XIRR_HEADER_LABEL,
  XIRR_HEADER_TITLE,
} from '../tableLayout';
import { useApi } from '../useApi';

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

function AssetTypeIcon({ category }: { category: string }) {
  if (category === 'real_estate') return <IconHome size={16} />;
  if (category === 'business') return <IconBusiness size={16} />;
  if (isInvestmentLedgerCategory(category)) return <IconTrendingUp size={16} />;
  if (category === 'fd' || category === 'rd') return <IconWallet size={16} />;
  if (category === 'gold' || category === 'silver' || category === 'jewellery')
    return <IconCoins size={16} />;
  if (category === 'bank' || category === 'cash') return <IconWallet size={16} />;
  return <IconFileText size={16} />;
}

function assetDetailPath(asset: Asset): string {
  return asset.category === 'business' ? `/businesses/${asset.id}` : `/assets/${asset.id}`;
}

function assetGroupOf(asset: Asset) {
  return assetGroupForClass(assetClass(asset));
}

/** Absolute gain or loss in rupees (never a percentage, which is misleading for SIPs). */
function gainLossValue(asset: Asset): { text: string; className: string } {
  if (!asset.current_value_available) return { text: 'Unavailable', className: 'muted' };
  if (asset.category === 'jewellery' && asset.invested_paise <= 0) {
    return { text: '—', className: 'muted' };
  }
  const gain = asset.current_value_paise - asset.invested_paise;
  if (gain > 0) return { text: `↑ ${formatInr(gain)}`, className: 'gain' };
  if (gain < 0) return { text: `↓ ${formatInr(Math.abs(gain))}`, className: 'loss' };
  return { text: '₹0', className: 'flat' };
}

function xirrDisplay(asset: Asset): { text: string; className: string } {
  if (!asset.xirr_pct) return { text: '—', className: 'muted' };
  return {
    text: asset.xirr_pct,
    className: asset.xirr_pct.startsWith('-') ? 'loss' : 'gain',
  };
}

interface FilteredXirrParams {
  status: AssetStatusFilter;
  group: string;
  search: string;
  owner: string | null;
  viewId: number | null;
  viewKey: string;
  enabled: boolean;
}

/**
 * Fetch the filtered XIRR for the current scope. The request key is part of the state so a
 * filter change immediately reads as loading (dash + Updating…) instead of showing the previous
 * group/search result; stale responses are ignored when the effect cleanup runs.
 */
function useFilteredAssetXirr(params: FilteredXirrParams): {
  data: AssetXirr | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
} {
  const { status, group, search, owner, viewId, viewKey, enabled } = params;
  const key = JSON.stringify([status, group, search, owner ?? '', viewId ?? null, viewKey]);
  const [tick, setTick] = useState(0);
  const [state, setState] = useState<{
    key: string;
    data: AssetXirr | null;
    loading: boolean;
    error: string | null;
  }>({ key: '', data: null, loading: true, error: null });

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    setState({ key, data: null, loading: true, error: null });
    api
      .assetXirr({
        status,
        group,
        search,
        owner,
        viewId,
      })
      .then(
        (result) => {
          if (!alive) return;
          setState({ key, data: result, loading: false, error: null });
        },
        (err: unknown) => {
          if (!alive) return;
          const authError = err instanceof ApiError && err.status === 401;
          setState({
            key,
            data: null,
            loading: false,
            error: authError ? null : errorMessage(err),
          });
        },
      );
    return () => {
      alive = false;
    };
  }, [enabled, key, tick, status, group, search, owner, viewId]);

  const matches = enabled && state.key === key;
  return {
    data: matches ? state.data : null,
    loading: !enabled || !matches || state.loading,
    error: matches ? state.error : null,
    reload: () => setTick((value) => value + 1),
  };
}

export default function AssetsPage() {
  const { owner, view, viewId, defaultOwnerName, ownersLoading, viewsLoading } =
    useOwnerFilter();
  const ownerParam = owner ?? undefined;
  const viewParam = viewId ?? undefined;
  const viewKey = view ? `${view.id}:${view.members.join('|')}` : '';
  const [params, setParams] = useSearchParams();
  const [status, setStatus] = useState<AssetStatusFilter>('active');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<AssetSortState>(DEFAULT_ASSET_SORT);
  const [debouncedSearch, setDebouncedSearch] = useState(search.trim());
  const [showForm, setShowForm] = useState(params.get('new') === '1');
  const [notice, setNotice] = useState<string | null>(null);
  const addButtonRef = useRef<HTMLButtonElement>(null);
  const categoryParam = params.get('category');
  const group = isAssetGroup(categoryParam) ? categoryParam : 'all';

  const { data: allAssets, loading, error, reload } = useApi(
    () => api.listAssets('all', ownerParam, undefined, viewParam),
    [ownerParam, viewParam, viewKey],
  );
  const assetGroupParam = group !== 'all' ? group : undefined;
  const { data: history } = useApi(
    () =>
      api.listHistory(
        ownerParam,
        viewParam,
        assetGroupParam ? { assetGroup: assetGroupParam } : undefined,
      ),
    [ownerParam, viewParam, viewKey, assetGroupParam],
  );

  // Wait for the owner/view bootstrap so a saved custom view does not request household XIRR.
  const scopeReady = !ownersLoading && !viewsLoading;
  useEffect(() => {
    const next = search.trim();
    if (next === debouncedSearch) return;
    const timer = window.setTimeout(() => setDebouncedSearch(next), 250);
    return () => window.clearTimeout(timer);
  }, [search, debouncedSearch]);
  const xirr = useFilteredAssetXirr({
    status,
    group,
    search: debouncedSearch,
    owner: ownerParam ?? null,
    viewId: viewParam ?? null,
    viewKey,
    enabled: scopeReady,
  });

  // The mobile "Add new" sheet links here with ?new=1. Open the form even if already mounted.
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
    scrollToTop();
  }

  function closeForm() {
    setShowForm(false);
    clearNewParam();
  }

  function changeGroup(value: string) {
    const next = new URLSearchParams(params);
    if (value === 'all') next.delete('category');
    else next.set('category', value);
    next.delete('new');
    setParams(next, { replace: true });
    setNotice(null);
  }

  function assetRowActions(asset: Asset): MenuAction[] {
    const to = assetDetailPath(asset);
    if (asset.category === 'business') {
      return [
        { label: 'View details', icon: <IconChevronRight size={15} />, to },
        { label: 'Edit business', icon: <IconEdit size={15} />, to: `${to}#edit` },
      ];
    }
    return [
      { label: 'View details', icon: <IconChevronRight size={15} />, to },
      { label: 'Edit asset', icon: <IconEdit size={15} />, to: `${to}#edit` },
      { label: 'Media & documents', icon: <IconFileText size={15} />, to: `${to}#media` },
    ];
  }

  function clearFilters() {
    const next = new URLSearchParams(params);
    next.delete('category');
    next.delete('new');
    setParams(next, { replace: true });
    setSearch('');
    const hasActive = (allAssets ?? []).some((asset) => asset.status === 'active');
    setStatus(hasActive ? 'active' : 'all');
    setNotice(null);
  }

  function handleCreated(asset: Asset) {
    setShowForm(false);
    const next = new URLSearchParams(params);
    next.delete('new');
    if (group !== 'all' && assetGroupOf(asset) !== group) next.delete('category');
    setParams(next, { replace: true });
    setNotice(`${asset.name} added.`);
    if (status !== 'active') setStatus('active');
    reload();
    xirr.reload();
  }

  const q = search.trim();
  const statusAssets =
    status === 'all'
      ? allAssets ?? []
      : (allAssets ?? []).filter((asset) => asset.status === status);
  const filtered = filterAssets(statusAssets, { group, search });
  const visible = sortAssets(filtered, sort, categoryLabel);
  function handleSort(key: AssetSortKey) {
    setSort((current) => toggleSort(current, key, defaultAssetSortDirection));
  }
  const summary = summarizeAssets(filtered);
  const gainCard = gainLossCard(filtered, status);
  const showAssetMom = status === 'active' && q === '';
  const assetsBaseline = previousMonthBaseline(history ?? [], currentMonthKolkata());
  const assetsValueMom = showAssetMom
    ? formatMomComparison(
        summary.totalValuePaise,
        assetsBaseline?.assets_paise,
        assetsBaseline?.month,
        true,
      )
    : { hintTone: 'muted' as const };
  const assetsInvestedMom = showAssetMom
    ? formatMomComparison(
        summary.totalInvestedPaise,
        assetsBaseline?.invested_paise,
        assetsBaseline?.month,
        true,
      )
    : { hintTone: 'muted' as const };
  const xirrView = xirrCardView({
    status,
    group,
    search,
    loading: xirr.loading || search.trim() !== debouncedSearch,
    error: xirr.error,
    data: xirr.data,
  });

  const groupOptions: TabOption<string>[] = ASSET_GROUPS.filter((option) => {
    if (option.value === 'all' || option.value === group) return true;
    return statusAssets.some((asset) => assetGroupOf(asset) === option.value);
  }).map((option) => {
    const count =
      option.value === 'all'
        ? statusAssets.length
        : statusAssets.filter((asset) => assetGroupOf(asset) === option.value).length;
    return { value: option.value, label: `${option.label} (${count})` };
  });

  const countLabel =
    status === 'active'
      ? `${filtered.length} active ${filtered.length === 1 ? 'asset' : 'assets'}`
      : status === 'all'
        ? `${filtered.length} ${filtered.length === 1 ? 'asset' : 'assets'} shown`
        : `${filtered.length} ${statusLabel(status).toLowerCase()} ${filtered.length === 1 ? 'asset' : 'assets'}`;

  const subtitleParts = allAssets
    ? [
        countLabel,
        `Total value ${formatInrSummary(summary.totalValuePaise)}`,
        owner ? `${owner}'s share` : view ? `${view.name} combined` : null,
      ].filter(Boolean)
    : [];

  const hasAnyAssets = (allAssets ?? []).length > 0;
  const hasActiveAssets = (allAssets ?? []).some((asset) => asset.status === 'active');
  const isFilterEmpty = hasAnyAssets && filtered.length === 0;
  const empty = EMPTY_COPY[status];
  const emptyTitle =
    q && filtered.length === 0 && statusAssets.length > 0
      ? 'No assets match your search'
      : group === 'all'
        ? empty.title
        : `No ${status === 'all' ? '' : `${status} `}assets in ${ASSET_GROUPS.find((g) => g.value === group)?.label}`;
  const emptyBody =
    q && filtered.length === 0 && statusAssets.length > 0
      ? 'Try a different name or clear the search.'
      : group === 'all'
        ? empty.body
        : 'No assets in this group match the current status filter. Choose All to see everything.';
  const showActiveRecovery =
    isFilterEmpty && status !== 'active' && hasActiveAssets && group === 'all' && !q;
  const emptySecondaryAction = isFilterEmpty
    ? showActiveRecovery
      ? {
          label: 'Show active assets',
          onClick: () => {
            setStatus('active');
            setNotice(null);
          },
        }
      : { label: 'Clear filters', onClick: clearFilters }
    : undefined;

  return (
    <div className="page assets-page">
      <PageHead
        title="Assets"
        sub={subtitleParts.join(' · ')}
        actions={
          <button ref={addButtonRef} type="button" className="btn" onClick={openForm}>
            <IconPlus size={16} /> Add asset
          </button>
        }
      />

      {notice && <Notice>{notice}</Notice>}

      {showForm && (
        <AddAssetForm
          defaultOwner={defaultOwnerName}
          defaultCategory={defaultCategoryForGroup(group)}
          returnFocusRef={addButtonRef}
          onCreated={handleCreated}
          onCancel={closeForm}
        />
      )}

      {loading && !allAssets ? (
        <Loading label="Loading assets…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : allAssets ? (
        <>
          <div className="summary-cards summary-cards-4" role="group" aria-label="Asset summary">
            <StatCard
              label="Total assets"
              value={formatInrSummary(summary.totalValuePaise)}
              hint={
                assetsValueMom.hint ? (
                  <span title={assetsValueMom.title}>{assetsValueMom.hint}</span>
                ) : undefined
              }
              hintTone={assetsValueMom.hintTone}
              icon={<IconWallet size={20} />}
              tone="blue"
            />
            <StatCard
              label="Total invested"
              value={formatInrSummary(summary.totalInvestedPaise)}
              hint={
                assetsInvestedMom.hint ? (
                  <span title={assetsInvestedMom.title}>{assetsInvestedMom.hint}</span>
                ) : undefined
              }
              hintTone={assetsInvestedMom.hintTone}
              icon={<IconTrendingUp size={20} />}
              tone="blue"
            />
            <StatCard
              label={gainCard.label}
              value={
                <span className={gainCard.valueClass}>
                  <Money value={gainCard.value} />
                </span>
              }
              hint={gainCard.hint}
              hintTone={gainCard.hintTone}
              icon={
                gainCard.tone === 'red' ? (
                  <IconTrendingDown size={20} />
                ) : (
                  <IconTrendingUp size={20} />
                )
              }
              tone={gainCard.tone}
            />
            <StatCard
              label={xirrView.label}
              labelAction={<XirrHint align="end" extraNote={xirrView.note} />}
              value={<span className={xirrView.valueClass}>{xirrView.value}</span>}
              hint={xirrView.hint}
              hintTone={xirrView.hintTone}
              icon={<IconTrendingUp size={20} />}
              tone={xirrView.tone}
            />
          </div>

          <div className="filter-bar">
            <Tabs
              label="Asset group"
              variant="pills"
              value={group}
              options={groupOptions}
              onChange={changeGroup}
              className="filter-pills"
            />
            <div className="filter-controls">
              <label className="search-field">
                <span className="sr-only">Search assets</span>
                <input
                  type="search"
                  className="input"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search assets…"
                  aria-label="Search assets"
                />
              </label>
              <label className="status-select-wrap">
                <span className="sr-only">Asset status</span>
                <select
                  className="input"
                  value={status}
                  onChange={(event) => {
                    setStatus(event.target.value as AssetStatusFilter);
                    setNotice(null);
                  }}
                  aria-label="Filter assets by status"
                >
                  <option value="active">Active</option>
                  <option value="sold">Sold</option>
                  <option value="archived">Archived</option>
                  <option value="all">All statuses</option>
                </select>
              </label>
              <MobileSortControl
                label="Sort assets"
                options={ASSET_SORT_OPTIONS}
                sort={sort}
                defaultDirection={defaultAssetSortDirection}
                onChange={setSort}
              />
            </div>
          </div>

          {filtered.length === 0 ? (
            <div className="card empty-card">
              <EmptyState
                title={emptyTitle}
                action={hasAnyAssets ? undefined : { label: 'Add asset', onClick: openForm }}
                secondaryAction={emptySecondaryAction}
              >
                {emptyBody}
              </EmptyState>
            </div>
          ) : (
            <>
              <div
                className="table-card desktop-only"
                role="region"
                aria-label="Assets table"
                tabIndex={0}
              >
                <table className="data-table assets-table">
                  <thead>
                    <tr>
                      <SortHeader label="Asset" column="name" sort={sort} onSort={handleSort} />
                      <SortHeader label="Type" column="type" sort={sort} onSort={handleSort} />
                      <SortHeader
                        label="Invested"
                        column="invested"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader
                        label="Current value"
                        column="current"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader
                        label="Gain / loss"
                        column="gain"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader
                        label={XIRR_HEADER_LABEL}
                        column="xirr"
                        align="num"
                        title={XIRR_HEADER_TITLE}
                        hint={<XirrHint align="end" />}
                        sort={sort}
                        onSort={handleSort}
                      />
                      <SortHeader
                        label="Last valued"
                        column="valued"
                        align="num"
                        sort={sort}
                        onSort={handleSort}
                      />
                      <th scope="col" className={tableColumnClass('actions')}>
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((asset) => {
                      const change = gainLossValue(asset);
                      const xirr = xirrDisplay(asset);
                      const cls = assetClass(asset);
                      const classOverridden = cls !== defaultAssetClass(asset.category);
                      const to = assetDetailPath(asset);
                      return (
                        <tr key={asset.id}>
                          <td>
                            <Link to={to} className="table-primary-link">
                              {asset.name}
                            </Link>
                            {asset.status !== 'active' && (
                              <span className="tag tag-gap">{statusLabel(asset.status)}</span>
                            )}
                          </td>
                          <td>
                            <span className="type-cell">
                              <span className="type-icon">
                                <AssetTypeIcon category={asset.category} />
                              </span>
                              {categoryLabel(asset.category)}
                            </span>
                            {classOverridden && (
                              <span
                                className="class-chip"
                                title="Chart class override"
                              >
                                {assetClassLabel(cls)}
                              </span>
                            )}
                          </td>
                          <td className="num fig">{formatInr(asset.invested_paise)}</td>
                          <td className="num fig strong">
                            {asset.current_value_available ? (
                              formatInr(asset.current_value_paise)
                            ) : (
                              <span
                                className="muted"
                                title={asset.valuation_message ?? 'Metal rate unavailable'}
                              >
                                Unavailable
                              </span>
                            )}
                          </td>
                          <td className={`num fig gainloss ${change.className}`}>{change.text}</td>
                          <td className={`num fig gainloss ${xirr.className}`}>
                            {xirr.text}
                          </td>
                          <td className="num muted">
                            <div>{formatShortDate(asset.valuation_on)}</div>
                            {asset.valuation_stale && (
                              <div className="valuation-stale-cell">
                                <StaleValuationBadge
                                  stale={asset.valuation_stale}
                                  ageDays={asset.valuation_age_days}
                                  valuationOn={asset.valuation_on}
                                />
                              </div>
                            )}
                          </td>
                          <td className="cell-action">
                            <ActionMenu
                              label={`Actions for ${asset.name}`}
                              actions={assetRowActions(asset)}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mobile-card-list assets-mobile-list">
                {visible.map((asset) => {
                  const change = gainLossValue(asset);
                  const xirr = xirrDisplay(asset);
                  const cls = assetClass(asset);
                  const classOverridden = cls !== defaultAssetClass(asset.category);
                  return (
                    <div key={asset.id} className="mobile-card asset-mobile-card">
                      <Link to={assetDetailPath(asset)} className="mobile-card-row">
                        <div className="mobile-card-main">
                          <div className="mobile-card-title">{asset.name}</div>
                          <div className="mobile-card-meta">
                            <span className="type-cell">
                              <span className="type-icon">
                                <AssetTypeIcon category={asset.category} />
                              </span>
                              {categoryLabel(asset.category)}
                              {classOverridden ? ` · Class: ${assetClassLabel(cls)}` : ''}
                            </span>
                          </div>
                          {asset.valuation_stale && (
                            <div className="mobile-card-stale">
                              <StaleValuationBadge
                                stale={asset.valuation_stale}
                                ageDays={asset.valuation_age_days}
                                valuationOn={asset.valuation_on}
                              />
                            </div>
                          )}
                        </div>
                        <div className="mobile-card-side">
                          <div className="mobile-card-value fig">
                            {asset.current_value_available ? (
                              formatInr(asset.current_value_paise)
                            ) : (
                              <span title={asset.valuation_message ?? 'Metal rate unavailable'}>
                                Unavailable
                              </span>
                            )}
                          </div>
                          <div className={`mobile-card-change fig ${change.className}`}>
                            {change.text}
                          </div>
                          <div className={`mobile-card-xirr fig ${xirr.className}`}>
                            XIRR {xirr.text}
                          </div>
                        </div>
                        <IconChevronRight size={18} className="mobile-card-chevron" />
                      </Link>
                      <div className="mobile-card-actions">
                        <ActionMenu
                          label={`Actions for ${asset.name}`}
                          actions={assetRowActions(asset)}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}

          <button type="button" className="fab" onClick={openForm} aria-label="Add asset">
            <IconPlus size={24} />
          </button>
        </>
      ) : null}
    </div>
  );
}

type AssetErrors = {
  name: string;
  depositAmount: string;
  depositRate: string;
  depositStart: string;
  depositTenure: string;
  units: string;
  nav: string;
  invested: string;
  acquiredOn: string;
  registration: string;
  brokerage: string;
  area: string;
  rate: string;
  weight: string;
  quality: string;
  grams: string;
  purity: string;
  current: string;
};

const ASSET_ERROR_ORDER: readonly (keyof AssetErrors)[] = [
  'name',
  'depositAmount',
  'depositRate',
  'depositStart',
  'depositTenure',
  'weight',
  'quality',
  'units',
  'nav',
  'invested',
  'grams',
  'purity',
  'current',
  'area',
  'rate',
  'registration',
  'brokerage',
  'acquiredOn',
];

const ASSET_FIELD_IDS: Record<keyof AssetErrors, string> = {
  name: 'asset-name',
  depositAmount: 'asset-deposit-amount',
  depositRate: 'asset-deposit-rate',
  depositStart: 'asset-deposit-start',
  depositTenure: 'asset-deposit-tenure',
  units: 'asset-units',
  nav: 'asset-nav',
  invested: 'asset-invested',
  acquiredOn: 'asset-acquired',
  registration: 'asset-registration',
  brokerage: 'asset-brokerage',
  area: 'asset-area-sqft',
  rate: 'asset-rate',
  weight: 'asset-jewellery-weight',
  quality: 'asset-jewellery-quality',
  grams: 'asset-metal-grams',
  purity: 'asset-metal-purity',
  current: 'asset-current',
};

function AddAssetForm({
  defaultOwner,
  defaultCategory,
  returnFocusRef,
  onCreated,
  onCancel,
}: {
  defaultOwner: string;
  defaultCategory: AssetCategory;
  returnFocusRef?: RefObject<HTMLElement | null>;
  onCreated: (asset: Asset) => void;
  onCancel: () => void;
}) {
  const [category, setCategory] = useState<AssetCategory>(defaultCategory);
  const [assetClassOverride, setAssetClassOverride] = useState<'' | AssetClass>('');
  const [name, setName] = useState('');
  const [owner, setOwner] = useState(defaultOwner);
  const [invested, setInvested] = useState('');
  const [units, setUnits] = useState('');
  const [navInput, setNavInput] = useState('');
  const [current, setCurrent] = useState('');
  const [registration, setRegistration] = useState('');
  const [brokerage, setBrokerage] = useState('');
  const [area, setArea] = useState('');
  const [rate, setRate] = useState('');
  const [grams, setGrams] = useState('');
  const [purity, setPurity] = useState('999');
  const [metalType, setMetalType] = useState('gold');
  const [quality, setQuality] = useState('22K');
  const [weight, setWeight] = useState('');
  const [acquiredOn, setAcquiredOn] = useState('');
  const [useDepositTerms, setUseDepositTerms] = useState(true);
  const [depositAmount, setDepositAmount] = useState('');
  const [depositRate, setDepositRate] = useState('');
  const [depositStartOn, setDepositStartOn] = useState('');
  const [depositTenure, setDepositTenure] = useState('');
  const [depositCompounding, setDepositCompounding] = useState<CompoundingFrequency>(
    DEFAULT_COMPOUNDING_FREQUENCY,
  );
  const [depositPayout, setDepositPayout] = useState<PayoutFrequency>(DEFAULT_PAYOUT_FREQUENCY);
  const [notes, setNotes] = useState('');
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [errors, setErrors] = useState<FieldErrors<keyof AssetErrors>>({});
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
  const isJewellery = category === 'jewellery';
  const isDeposit = category === 'fd' || category === 'rd';
  const depositCategory = category as DepositCategory;
  const isDepositTerms = isDeposit && useDepositTerms;
  const isInvestment = isInvestmentLedgerCategory(category);
  const isUnitsNav = category === 'stocks' || category === 'mutual_funds';
  const unitsNavParsed = isUnitsNav
    ? parseUnitsNavInputs(units, navInput)
    : ({ status: 'empty' } as const);
  const unitsNavReady = unitsNavParsed.status === 'ok';
  const isCash = category === 'cash';
  const needsAcquiredDate = [
    'real_estate',
    'stocks',
    'mutual_funds',
    'nps',
    'epf',
    'fd',
    'rd',
    'gold',
    'silver',
    'other',
  ].includes(category);

  useEffect(() => {
    if (isMetal && !purityOptions(category).some((option) => option.value === purity)) {
      setPurity('999');
    }
  }, [category, isMetal, purity]);

  const gramsValue = parsePositiveNumber(grams);
  const weightValue = parsePositiveNumber(weight);
  const jewelleryPurityKey = isJewellery ? jewelleryPurity(metalType, quality) : null;
  const selectedRate = isJewellery
    ? jewelleryPurityKey
      ? metalRateForPurity(metalRates, metalType, jewelleryPurityKey)
      : null
    : isMetal
      ? metalRateForPurity(metalRates, category, purity)
      : null;
  const metalPreviewPaise = isJewellery
    ? weightValue !== null && selectedRate !== null
      ? metalValuePaise(weightValue, selectedRate)
      : null
    : isMetal && gramsValue !== null && selectedRate !== null
      ? metalValuePaise(gramsValue, selectedRate)
      : null;
  const jewelleryBuyPaise = isJewellery ? (invested.trim() === '' ? 0 : rupeesToPaise(invested)) : null;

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
  const rateEntered = isRealEstate && rate.trim() !== '';
  const parsedRatePaise = rateEntered ? parseRatePaise(rate, rupeesToPaise) : null;
  const parsedAreaSqft = area.trim() === '' ? null : parseAreaSqft(area);
  const computedRateValue =
    isRealEstate && parsedRatePaise !== null && parsedAreaSqft !== null
      ? realEstateValuePaise(area, parsedRatePaise)
      : null;

  const today = todayKolkata();
  const depositAmountPaise =
    isDepositTerms && depositAmount.trim() !== '' ? rupeesToPaise(depositAmount) : null;
  const depositTenureValue = isDepositTerms ? parseTenureMonths(depositTenure) : null;
  const depositStartValid = isDepositTerms ? parseIsoDate(depositStartOn) : null;
  const depositMaturityPreview =
    depositStartValid !== null && depositTenureValue !== null
      ? addDepositMonths(depositStartValid, depositTenureValue)
      : null;
  const depositPreviewDetails: Record<string, unknown> = {
    [depositCategory === 'rd' ? 'monthly_installment_paise' : 'principal_paise']:
      depositAmountPaise,
    annual_rate_pct: depositRate.trim(),
    start_on: depositStartOn,
    tenure_months: depositTenure.trim(),
    compounding_frequency: depositCompounding,
    payout_frequency: depositCategory === 'rd' ? 'cumulative' : depositPayout,
  };
  const depositPreview = isDepositTerms
    ? computeDepositSummary(depositPreviewDetails, depositCategory, today)
    : null;

  function clearFieldError(field: keyof AssetErrors) {
    setErrors((currentErrors) =>
      currentErrors[field] ? { ...currentErrors, [field]: undefined } : currentErrors,
    );
  }

  function reportErrors(nextErrors: FieldErrors<keyof AssetErrors>) {
    if (nextErrors.registration || nextErrors.brokerage) setDetailsOpen(true);
    setErrors(nextErrors);
    setError(null);
    window.requestAnimationFrame(() =>
      focusInvalidField(nextErrors, ASSET_ERROR_ORDER, ASSET_FIELD_IDS),
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    const nextErrors: FieldErrors<keyof AssetErrors> = {};
    if (!trimmedName) nextErrors.name = 'Enter a name for the asset.';

    if (isDepositTerms) {
      if (
        depositAmountPaise === null ||
        depositAmountPaise <= 0 ||
        depositAmountPaise > MAX_DEPOSIT_AMOUNT_PAISE
      ) {
        nextErrors.depositAmount =
          depositCategory === 'fd'
            ? 'Enter the deposit amount in rupees, for example 100000.'
            : 'Enter the monthly installment in rupees, for example 5000.';
      }
      const rateValue = parseDepositRatePct(depositRate);
      if (rateValue === null) {
        nextErrors.depositRate =
          'Enter an annual interest rate between 0 and 100, up to 4 decimals, e.g. 7.25.';
      }
      const startValue = parseIsoDate(depositStartOn);
      if (startValue === null) {
        nextErrors.depositStart = 'Enter the deposit start date.';
      } else if (startValue > today) {
        nextErrors.depositStart = 'Start date cannot be in the future.';
      }
      const tenureValue = parseTenureMonths(depositTenure);
      if (tenureValue === null) {
        nextErrors.depositTenure = 'Enter the tenure as a whole number of months from 1 to 600.';
      }
      if (Object.values(nextErrors).some(Boolean)) {
        reportErrors(nextErrors);
        return;
      }
      const payoutValue: PayoutFrequency =
        depositCategory === 'rd' ? 'cumulative' : depositPayout;
      const compoundingValue: CompoundingFrequency =
        payoutValue === 'periodic' ? 'simple' : depositCompounding;
      const details: Record<string, unknown> = {
        ...(assetClassOverride ? { asset_class: assetClassOverride } : {}),
        [depositCategory === 'rd' ? 'monthly_installment_paise' : 'principal_paise']:
          depositAmountPaise,
        annual_rate_pct: rateValue,
        start_on: startValue,
        tenure_months: tenureValue,
        compounding_frequency: compoundingValue,
        payout_frequency: payoutValue,
      };
      const summary = computeDepositSummary(details, depositCategory, today);
      if (summary === null) {
        nextErrors.depositAmount =
          'Check the deposit terms: the maturity value is too large or the terms are invalid.';
        reportErrors(nextErrors);
        return;
      }
      setErrors({});
      const body: AssetCreateInput = {
        category,
        name: trimmedName,
        invested_paise: summary.invested_paise,
        acquired_on: startValue ?? undefined,
        details,
      };
      if (owner) body.owner_allocations = { [owner]: 100 };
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
      return;
    }

    if (unitsNavParsed.status === 'error') {
      if (/NAV/i.test(unitsNavParsed.error) && !/units/i.test(unitsNavParsed.error)) {
        nextErrors.nav = unitsNavParsed.error;
      } else {
        nextErrors.units = unitsNavParsed.error;
      }
    }
    const unitsNavActive = unitsNavParsed.status === 'ok';
    const investedPaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
    if (investedPaise === null || investedPaise < (isRealEstate || isMetal ? 1 : 0)) {
      nextErrors.invested = isRealEstate
        ? 'Enter the property price in rupees, for example 4500000.'
        : isMetal
          ? 'Enter the purchase price in rupees, for example 84000.'
          : isJewellery
            ? 'Enter the buy price in rupees, or leave it blank.'
            : isBusiness
              ? 'Enter the opening investment in rupees, for example 1000000.'
              : isInvestment
                ? 'Enter the opening contribution in rupees, for example 50000.'
                : isCash
                  ? 'Enter the cash balance in rupees, for example 5000.'
                  : 'Enter the invested amount in rupees, for example 500000.';
    } else if (isJewellery && invested.trim() !== '' && investedPaise <= 0) {
      nextErrors.invested = 'Enter the buy price as a positive amount in rupees, or leave it blank.';
    }

    if (needsAcquiredDate && !acquiredOn) {
      nextErrors.acquiredOn =
        'Enter the date this asset was acquired or first funded so XIRR can be calculated.';
    }

    let rateComputedPaise: number | null = null;
    if (isRealEstate) {
      if (parsedRegistration === null || parsedRegistration < 0) {
        nextErrors.registration = 'Enter registration charges in rupees, or leave the field blank.';
      }
      if (parsedBrokerage === null || parsedBrokerage < 0) {
        nextErrors.brokerage = 'Enter brokerage in rupees, or leave the field blank.';
      }
      let areaValue: number | null = null;
      if (area.trim() !== '') {
        areaValue = parseAreaSqft(area);
        if (areaValue === null) {
          nextErrors.area =
            'Enter the area in sq.ft as a positive number (up to 10,000,000 and 6 decimals), or leave it blank.';
        }
      }
      if (rateEntered) {
        if (parsedRatePaise === null) {
          nextErrors.rate =
            'Enter the current rate in rupees per sq.ft, for example 5000, or leave it blank.';
        } else if (areaValue === null) {
          nextErrors.area = 'Enter the area in sq.ft to value the property from a current rate.';
        } else {
          rateComputedPaise = realEstateValuePaise(area, parsedRatePaise);
          if (rateComputedPaise === null) {
            nextErrors.rate = 'Area × rate is too large; check the area and current rate.';
          }
        }
      }
    } else if (isJewellery) {
      if (weightValue === null) {
        nextErrors.weight = 'Enter the weight in grams as a positive number, for example 10.';
      }
      if (!jewelleryQualities(metalType).some((option) => option.value === quality)) {
        nextErrors.quality = 'Choose a quality for the selected metal.';
      }
    } else if (isMetal) {
      if (gramsValue === null) {
        nextErrors.grams = 'Enter the weight in grams as a positive number, for example 10.';
      }
      if (!purityOptions(category).some((option) => option.value === purity)) {
        nextErrors.purity = 'Choose a purity for this metal.';
      }
    }

    const baseInvested = investedPaise ?? 0;
    let totalInvestedPaise = baseInvested;
    if (isRealEstate) {
      totalInvestedPaise = baseInvested + (parsedRegistration ?? 0) + (parsedBrokerage ?? 0);
    }
    let currentPaise: number | null = isBusiness ? totalInvestedPaise : null;
    if (!isBusiness && rateComputedPaise === null && !unitsNavActive) {
      currentPaise = current.trim() === '' ? totalInvestedPaise : rupeesToPaise(current);
      if (currentPaise === null || currentPaise < 0) {
        nextErrors.current = 'Enter the current value in rupees, for example 650000.';
      }
    }

    if (Object.values(nextErrors).some(Boolean)) {
      reportErrors(nextErrors);
      return;
    }
    setErrors({});

    const details: Record<string, unknown> = {};
    if (assetClassOverride) details.asset_class = assetClassOverride;
    if (isRealEstate) {
      details.base_price_paise = baseInvested;
      details.registration_paise = parsedRegistration ?? 0;
      details.brokerage_paise = parsedBrokerage ?? 0;
      const areaValue = area.trim() !== '' ? parseAreaSqft(area) : null;
      if (areaValue !== null) details.area_sqft = areaValue;
      if (rateComputedPaise !== null && parsedRatePaise !== null) {
        details.rate_paise_per_sqft = parsedRatePaise;
      }
    } else if (isJewellery) {
      details.metal_type = metalType;
      details.quality = quality;
      details.weight_gms = weightValue;
    } else if (isMetal) {
      details.grams = gramsValue;
      details.purity = purity;
    }

    const body: AssetCreateInput = {
      category,
      name: trimmedName,
      invested_paise: totalInvestedPaise,
    };
    if (
      !isBusiness &&
      !isJewellery &&
      rateComputedPaise === null &&
      !unitsNavReady &&
      currentPaise !== null
    ) {
      body.current_value_paise = currentPaise;
    }
    if (unitsNavParsed.status === 'ok') {
      body.units = unitsNavParsed.preview.units;
      body.nav_paise = unitsNavParsed.preview.navPaise;
    }
    if (owner) body.owner_allocations = { [owner]: 100 };
    if (isRealEstate || isMetal || isJewellery || assetClassOverride) body.details = details;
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

  const copy = assetAddCopy(category);

  return (
    <FormSheet
      open
      title="Add asset"
      intro={copy.intro}
      onClose={onCancel}
      onSubmit={handleSubmit}
      busy={busy}
      submitLabel="Add asset"
      busyLabel="Adding asset…"
      errorSummary={<FormErrorSummary errors={errors} serverError={error} />}
      returnFocusRef={returnFocusRef}
    >
      <section className="edit-form-section" aria-labelledby="add-asset-basics-title">
        <div className="edit-form-section-head">
          <h3 id="add-asset-basics-title" className="serif form-subhead">
            Basic details
          </h3>
          <p className="hint">Choose what you are adding and how it is grouped.</p>
        </div>
        <div className="form-grid">
          <Field label="Category" htmlFor="asset-category">
            <select
              id="asset-category"
              className="input"
              value={category}
              onChange={(event) => {
                const next = event.target.value as AssetCategory;
                setCategory(next);
                setErrors({});
                if (next === 'fd' || next === 'rd') {
                  setUseDepositTerms(true);
                  if (next === 'rd') setDepositPayout('cumulative');
                }
              }}
            >
              {ASSET_CATEGORIES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Asset class (for charts)"
            htmlFor="asset-class"
            hint="Used in allocation charts. Auto follows the category."
          >
            <select
              id="asset-class"
              className="input"
              value={assetClassOverride}
              onChange={(event) =>
                setAssetClassOverride(event.target.value as '' | AssetClass)
              }
            >
              <option value="">Auto · {assetClassLabel(defaultAssetClass(category))}</option>
              {ASSET_CLASSES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Name" htmlFor="asset-name" error={errors.name}>
            <input
              id="asset-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              placeholder="e.g. Family home"
              autoComplete="off"
              {...invalidFieldProps('asset-name', errors.name)}
            />
          </Field>
        </div>
      </section>

      <section className="edit-form-section" aria-labelledby="add-asset-ownership-title">
        <div className="edit-form-section-head">
          <h3 id="add-asset-ownership-title" className="serif form-subhead">
            Ownership
          </h3>
          <p className="hint">
            Assign who owns this asset. Add family members in Settings or split ownership after
            saving.
          </p>
        </div>
        <div className="form-grid">
          <Field label="Family member" htmlFor="asset-owner">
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
        </div>
      </section>

      <section className="edit-form-section" aria-labelledby="add-asset-details-title">
        <div className="edit-form-section-head">
          <h3 id="add-asset-details-title" className="serif form-subhead">
            {copy.detailsHeading}
          </h3>
          <p className="hint">{copy.detailsHint}</p>
        </div>
        <div className="form-grid">
          {isJewellery && (
            <JewelleryFields
              metalType={metalType}
              onMetalTypeChange={setMetalType}
              quality={quality}
              onQualityChange={(value) => {
                setQuality(value);
                clearFieldError('quality');
              }}
              weight={weight}
              onWeightChange={(value) => {
                setWeight(value);
                clearFieldError('weight');
              }}
              idPrefix="asset-jewellery"
              errors={{ weight: errors.weight, quality: errors.quality }}
            />
          )}
          {isMetal && (
            <MetalFields
              category={category}
              grams={grams}
              onGramsChange={(value) => {
                setGrams(value);
                clearFieldError('grams');
              }}
              purity={purity}
              onPurityChange={(value) => {
                setPurity(value);
                clearFieldError('purity');
              }}
              idPrefix="asset-metal"
              errors={{ grams: errors.grams, purity: errors.purity }}
            />
          )}
          {isDeposit && (
            <DepositFields
              category={depositCategory}
              useTerms={useDepositTerms}
              onUseTermsChange={(value) => {
                setUseDepositTerms(value);
                setErrors({});
                if (!value && depositPreview) {
                  setInvested(paiseToRupeesInput(depositPreview.invested_paise));
                  setCurrent(paiseToRupeesInput(depositPreview.current_value_paise));
                  if (depositStartOn) setAcquiredOn(depositStartOn);
                }
              }}
              amount={depositAmount}
              onAmountChange={(value) => {
                setDepositAmount(value);
                clearFieldError('depositAmount');
              }}
              rate={depositRate}
              onRateChange={(value) => {
                setDepositRate(value);
                clearFieldError('depositRate');
              }}
              startOn={depositStartOn}
              onStartOnChange={(value) => {
                setDepositStartOn(value);
                clearFieldError('depositStart');
              }}
              tenureMonths={depositTenure}
              onTenureMonthsChange={(value) => {
                setDepositTenure(value);
                clearFieldError('depositTenure');
              }}
              compounding={depositCompounding}
              onCompoundingChange={setDepositCompounding}
              payout={depositCategory === 'rd' ? 'cumulative' : depositPayout}
              onPayoutChange={(value) => {
                setDepositPayout(value);
                if (value === 'periodic') setDepositCompounding('simple');
              }}
              summary={depositPreview}
              maturityOnPreview={depositMaturityPreview}
              idPrefix="asset-deposit"
              disabled={busy}
              errors={{
                amount: errors.depositAmount,
                rate: errors.depositRate,
                start: errors.depositStart,
                tenure: errors.depositTenure,
              }}
            />
          )}
          {!isDepositTerms && (
            <Field
              label={
                isRealEstate
                  ? 'Property price (₹)'
                  : isJewellery
                    ? 'Buy price (₹)'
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
                  : isJewellery
                    ? 'Optional total paid including making charges and GST.'
                    : isMetal
                      ? 'What you paid for this gold or silver.'
                      : isBusiness
                        ? 'First capital you put into this business.'
                        : isInvestment
                          ? 'First amount put in.'
                          : isCash
                            ? 'Cash on hand right now.'
                            : 'What it cost, including purchase costs.'
              }
              error={errors.invested}
            >
              <input
                id="asset-invested"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={invested}
                onChange={(event) => {
                  setInvested(event.target.value);
                  clearFieldError('invested');
                }}
                placeholder="e.g. 500000"
                autoComplete="off"
                {...invalidFieldProps('asset-invested', errors.invested)}
              />
            </Field>
          )}
          {isUnitsNav && (
            <>
              <Field
                label="Units (optional)"
                htmlFor="asset-units"
                hint="Positive number, up to 6 decimals. Fill both units and NAV or leave both blank."
                error={errors.units}
              >
                <input
                  id="asset-units"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={units}
                  onChange={(event) => {
                    setUnits(event.target.value);
                    clearFieldError('units');
                  }}
                  placeholder="e.g. 10.5"
                  autoComplete="off"
                  {...invalidFieldProps('asset-units', errors.units)}
                />
              </Field>
              <Field
                label="NAV per unit (₹, optional)"
                htmlFor="asset-nav"
                hint="Price per unit in rupees, up to 6 decimals."
                error={errors.nav}
              >
                <input
                  id="asset-nav"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={navInput}
                  onChange={(event) => {
                    setNavInput(event.target.value);
                    clearFieldError('nav');
                  }}
                  placeholder="e.g. 123.4567"
                  autoComplete="off"
                  {...invalidFieldProps('asset-nav', errors.nav)}
                />
              </Field>
            </>
          )}
          {!isMetal && !isJewellery && !isBusiness && !isCash && !isDepositTerms && (
            <Field
              label="Current value (₹)"
              htmlFor="asset-current"
              hint={
                isRealEstate && rateEntered
                  ? 'Calculated as area × current rate.'
                  : isRealEstate
                    ? 'Leave blank to use the total cost.'
                    : unitsNavReady
                      ? 'Calculated as units × NAV per unit.'
                      : isInvestment
                        ? 'Optional; leave blank to match opening contribution.'
                        : 'Leave blank to use the invested amount.'
              }
              error={errors.current}
            >
              <input
                id="asset-current"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={
                  isRealEstate && rateEntered
                    ? computedRateValue !== null
                      ? paiseToRupeesInput(computedRateValue)
                      : ''
                    : unitsNavParsed.status === 'ok'
                      ? paiseBigToRupeesInput(unitsNavParsed.preview.valuePaise)
                      : current
                }
                onChange={(event) => {
                  setCurrent(event.target.value);
                  clearFieldError('current');
                }}
                readOnly={(isRealEstate && rateEntered) || unitsNavReady}
                aria-readonly={
                  (isRealEstate && rateEntered) || unitsNavReady ? true : undefined
                }
                placeholder={
                  isRealEstate && rateEntered
                    ? 'Calculated'
                    : unitsNavReady
                      ? 'Calculated'
                      : 'e.g. 650000'
                }
                autoComplete="off"
                {...invalidFieldProps('asset-current', errors.current)}
              />
            </Field>
          )}
          {isRealEstate && (
            <>
              <Field
                label="Area (sq.ft)"
                htmlFor="asset-area-sqft"
                hint="Optional. Positive number, up to 6 decimals."
                error={errors.area}
              >
                <input
                  id="asset-area-sqft"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={area}
                  onChange={(event) => {
                    setArea(event.target.value);
                    clearFieldError('area');
                  }}
                  placeholder="e.g. 1200"
                  autoComplete="off"
                  {...invalidFieldProps('asset-area-sqft', errors.area)}
                />
              </Field>
              <Field
                label="Current rate (₹ per sq.ft)"
                htmlFor="asset-rate"
                hint="Optional. Needs an area; records a dated rate entry."
                error={errors.rate}
              >
                <input
                  id="asset-rate"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={rate}
                  onChange={(event) => {
                    setRate(event.target.value);
                    clearFieldError('rate');
                  }}
                  placeholder="e.g. 5000"
                  autoComplete="off"
                  {...invalidFieldProps('asset-rate', errors.rate)}
                />
              </Field>
            </>
          )}
          {!isCash && !isDepositTerms && (
            <Field
              label={
                isBusiness
                  ? 'Business start date'
                  : isInvestment
                    ? 'First contribution date'
                    : isJewellery
                      ? 'Purchase date'
                      : 'Acquired on'
              }
              htmlFor="asset-acquired"
              hint={
                isInvestment
                  ? 'Required for XIRR.'
                  : isBusiness
                    ? 'Optional. Defaults to today.'
                    : isJewellery
                      ? 'Optional. Used for XIRR when a buy price is also entered.'
                      : needsAcquiredDate
                        ? 'Required for XIRR. Enter the original purchase date.'
                        : 'Optional.'
              }
              error={errors.acquiredOn}
            >
              <input
                id="asset-acquired"
                className="input"
                type="date"
                value={acquiredOn}
                onChange={(event) => {
                  setAcquiredOn(event.target.value);
                  clearFieldError('acquiredOn');
                }}
                {...invalidFieldProps('asset-acquired', errors.acquiredOn)}
              />
              {copy.acquiredHelp && (
                <details className="form-help-details">
                  <summary>{copy.acquiredHelp.summary}</summary>
                  <p>{copy.acquiredHelp.body}</p>
                </details>
              )}
            </Field>
          )}
        </div>

        {isRealEstate && (
          <div className="form-optional">
            <button
              type="button"
              className="form-optional-toggle"
              aria-expanded={detailsOpen}
              aria-controls="asset-optional-details"
              onClick={() => setDetailsOpen((open) => !open)}
            >
              {detailsOpen ? 'Hide details' : 'Add details'}
              <span className="form-optional-hint">Registration and brokerage charges</span>
            </button>
            <div
              id="asset-optional-details"
              className="form-grid form-optional-body"
              hidden={!detailsOpen}
            >
              <Field
                label="Registration charges (₹)"
                htmlFor="asset-registration"
                hint="Optional. Added to the total cost."
                error={errors.registration}
              >
                <input
                  id="asset-registration"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={registration}
                  onChange={(event) => {
                    setRegistration(event.target.value);
                    clearFieldError('registration');
                  }}
                  placeholder="e.g. 150000"
                  autoComplete="off"
                  {...invalidFieldProps('asset-registration', errors.registration)}
                />
              </Field>
              <Field
                label="Brokerage (₹)"
                htmlFor="asset-brokerage"
                hint="Optional. Added to the total cost."
                error={errors.brokerage}
              >
                <input
                  id="asset-brokerage"
                  className="input fig"
                  type="text"
                  inputMode="decimal"
                  value={brokerage}
                  onChange={(event) => {
                    setBrokerage(event.target.value);
                    clearFieldError('brokerage');
                  }}
                  placeholder="e.g. 50000"
                  autoComplete="off"
                  {...invalidFieldProps('asset-brokerage', errors.brokerage)}
                />
              </Field>
            </div>
          </div>
        )}

        {isUnitsNav && unitsNavParsed.status === 'ok' && (
          <p className="edit-preview" id="asset-units-nav-preview" role="status" aria-live="polite">
            <strong>Current value: {formatInrBig(unitsNavParsed.preview.valuePaise)}</strong> (
            {unitsNavParsed.preview.units} units ×{' '}
            {formatNavPaiseRupees(unitsNavParsed.preview.navPaise)}/unit). Rounded half-up to
            paise; recorded as an opening value update.
          </p>
        )}
        {isUnitsNav && unitsNavParsed.status === 'error' && (
          <p className="edit-preview" role="status" aria-live="polite">
            Units and NAV: {unitsNavParsed.error}
          </p>
        )}
        {isJewellery && (
          <p className="edit-preview" role="status">
            {metalPreviewPaise !== null && selectedRate !== null ? (
              <>
                <strong>Current value: {formatInr(metalPreviewPaise)}</strong> (
                {weightValue} g × {formatRateValue(selectedRate)}/g,{' '}
                {jewelleryMetalLabel(metalType)} {jewelleryQualityLabel(metalType, quality)}).
                Updates automatically with live metal rates.
                {jewelleryBuyPaise !== null && jewelleryBuyPaise > 0 ? (
                  <>
                    {' '}
                    {metalPreviewPaise >= jewelleryBuyPaise
                      ? `Gain ${formatInr(metalPreviewPaise - jewelleryBuyPaise)} vs buy price.`
                      : `Loss ${formatInr(jewelleryBuyPaise - metalPreviewPaise)} vs buy price.`}
                  </>
                ) : null}
              </>
            ) : (
              <>
                <strong>Current value unavailable.</strong>{' '}
                {jewelleryMetalLabel(metalType)} {quality} rate is not set. Refresh live metal
                rates or save a manual override in Settings; this item will not count towards net
                worth until a rate is available.
              </>
            )}
          </p>
        )}
        {isMetal && (
          <p className="edit-preview" role="status">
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
          <p className="edit-preview" role="status">
            <strong>
              Total cost: {totalCostPaise !== null ? formatInr(totalCostPaise) : 'Not calculated'}
            </strong>{' '}
            (property price + registration charges + brokerage)
            {rateEntered && computedRateValue !== null && parsedRatePaise !== null && (
              <>
                {' · '}
                <strong>Current value: {formatInr(computedRateValue)}</strong> ({area.trim()}{' '}
                sq.ft × {formatInr(parsedRatePaise)}/sq.ft)
              </>
            )}
            {rateEntered && computedRateValue === null && (
              <> · Enter a valid area and rate to calculate the current value.</>
            )}
          </p>
        )}
        {isDepositTerms && (
          <p className="edit-preview" role="status">
            {depositPreview ? (
              <>
                <strong>Current value: {formatInr(depositPreview.current_value_paise)}</strong> as
                of today ·{' '}
                <strong>Maturity value: {formatInr(depositPreview.maturity_value_paise)}</strong>{' '}
                on {formatShortDate(depositPreview.maturity_on)} · Invested{' '}
                {formatInr(depositPreview.invested_paise)}
                {depositPreview.kind === 'rd' &&
                  ` (${depositPreview.installments_paid} of ${depositPreview.installments_total} installments paid)`}
                {depositPreview.payout_frequency === 'periodic' &&
                  ` · Interest paid out over term ${formatInr(depositPreview.total_interest_paise)}; excluded from current value`}
                .
              </>
            ) : (
              'Enter valid deposit terms to preview the maturity date, current accrued value and maturity value.'
            )}
          </p>
        )}
      </section>

      <section className="edit-form-section" aria-labelledby="add-asset-notes-title">
        <div className="edit-form-section-head">
          <h3 id="add-asset-notes-title" className="serif form-subhead">
            Notes
          </h3>
          <p className="hint">Optional context you want to remember about this asset.</p>
        </div>
        <button
          type="button"
          className="form-optional-toggle"
          aria-expanded={notesOpen}
          aria-controls="add-asset-notes-fields"
          onClick={() => setNotesOpen((open) => !open)}
        >
          {notesOpen ? 'Hide notes' : 'Add notes'}
        </button>
        <div id="add-asset-notes-fields" className="form-optional-body" hidden={!notesOpen}>
          <Field label="Notes" htmlFor="asset-notes">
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
      </section>
    </FormSheet>
  );
}
