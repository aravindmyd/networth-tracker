import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type Asset,
  type AssetCategory,
  type AssetUpdateInput,
  type BusinessSummary,
  type BusinessTransaction,
  type BusinessTransactionKind,
  type InvestmentMemberLedgers,
  type InvestmentSummary,
  type InvestmentTransaction,
  type InvestmentTransactionKind,
  type MetalRates,
} from '../api';
import {
  EmptyState,
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Money,
  Notice,
  PageHead,
  StaleValuationBadge,
} from '../components/ui';
import {
  IconCalendar,
  IconChevronRight,
  IconCoins,
  IconEdit,
  IconFileText,
  IconHome,
  IconInfo,
  IconList,
  IconPiggyBank,
  IconTrendingUp,
  IconUsers,
  IconWallet,
} from '../components/icons';
import { assetEditCopy } from '../editCopy';
import {
  ASSET_PANEL_META,
  assetOverviewGroups,
  availableAssetPanels,
  type AssetOverviewInput,
  type AssetPanelId,
} from '../detailSections';
import { MetalFields } from '../components/MetalFields';
import { JewelleryFields } from '../components/JewelleryFields';
import { DepositFields } from '../components/DepositFields';
import { AssetImages } from '../components/AssetImages';
import { DocumentsPanel } from '../components/DocumentsPanel';
import {
  addDepositMonths,
  compoundingLabel,
  computeDepositSummary,
  COMPOUNDING_OPTIONS,
  DEFAULT_COMPOUNDING_FREQUENCY,
  DEFAULT_PAYOUT_FREQUENCY,
  MAX_DEPOSIT_AMOUNT_PAISE,
  PAYOUT_OPTIONS,
  payoutLabel,
  parseDepositRatePct,
  parseIsoDate,
  parseTenureMonths,
  type CompoundingFrequency,
  type DepositCategory,
  type PayoutFrequency,
} from '../deposits';
import {
  formatDate,
  formatInr,
  formatMonth,
  formatRateValue,
  formatShortDate,
  paiseToRupeesInput,
  rupeesToPaise,
  todayISO,
  todayKolkata,
} from '../format';
import {
  ASSET_CATEGORIES,
  ASSET_CLASSES,
  type AssetClass,
  assetClass,
  assetClassLabel,
  categoryLabel,
  defaultAssetClass,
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
import {
  canUpsertRateHistory,
  MAX_RATE_HISTORY_ENTRIES,
  parseAreaSqft,
  parseRateHistory,
  parseRatePaise,
  realEstateValuePaise,
  upsertRateHistory,
} from '../realEstate';
import {
  nextMemberTabIndex,
  ownershipNotice,
  pruneSelectedMember,
  resolveMemberLedger,
  xirrCoverageCaption,
} from '../investmentLedger';
import {
  formatInrBig,
  formatNavPaiseRupees,
  navPaiseToRupeesInput,
  parseUnitsNavInputs,
  unitsToInput,
} from '../investmentUnits';
import { useApi } from '../useApi';

function detailNumber(details: Record<string, unknown> | undefined, key: string): number | null {
  const value = details?.[key];
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

interface OwnerShareRow {
  key: number;
  owner: string;
  share: string;
}

function parseWholePercent(value: string): number | null {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  return Number.isInteger(parsed) && parsed >= 1 && parsed <= 100 ? parsed : null;
}

function ownerSelectId(index: number): string {
  return index === 0 ? 'edit-asset-owner' : `edit-asset-owner-${index + 1}`;
}

function shareInputId(index: number): string {
  return index === 0 ? 'edit-asset-share' : `edit-asset-share-${index + 1}`;
}

export default function AssetDetailPage() {
  const { id } = useParams<{ id: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const assetId = Number(id);
  const validId = Number.isInteger(assetId) && assetId > 0;

  const {
    data: asset,
    loading,
    error,
    reload,
  } = useApi<Asset>(() => {
    if (!validId) return Promise.reject(new ApiError(404, 'That asset could not be found.'));
    return api.getAsset(assetId);
  }, [assetId, validId]);

  const [notice, setNotice] = useState<string | null>(null);
  const [editFocusOwnership, setEditFocusOwnership] = useState(false);
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const cancelArchiveRef = useRef<HTMLButtonElement>(null);
  const detailPanelRef = useRef<HTMLDivElement>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [busyArchive, setBusyArchive] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (!confirmRemove) return;
    const frame = window.requestAnimationFrame(() => {
      cancelArchiveRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [confirmRemove]);

  function handleDone(message: string) {
    setNotice(message);
    reload();
    if (message.startsWith('Sale recorded')) {
      navigate(`/assets/${assetId}`, { replace: true });
    }
    window.scrollTo(0, 0);
  }

  function openEdit(focusOwnership = false) {
    setNotice(null);
    setActionError(null);
    setConfirmRemove(false);
    setEditFocusOwnership(focusOwnership);
    navigate(`/assets/${assetId}#edit`);
  }

  function closeEdit() {
    setEditFocusOwnership(false);
    navigate(`/assets/${assetId}`);
    window.requestAnimationFrame(() => editButtonRef.current?.focus());
  }

  function handleSaved(updated: Asset) {
    setEditFocusOwnership(false);
    setNotice(`${updated.name} updated.`);
    reload();
    navigate(`/assets/${assetId}`);
    window.scrollTo(0, 0);
  }

  async function changeStatus(next: 'archived' | 'active') {
    if (!asset || busyArchive) return;
    setBusyArchive(true);
    setActionError(null);
    try {
      const updated = await api.updateAsset(asset.id, { status: next });
      setConfirmRemove(false);
      setNotice(
        next === 'archived'
          ? `${updated.name} archived. It is now in Archived and no longer counts towards net worth.`
          : `${updated.name} restored to active assets.`,
      );
      reload();
      navigate(`/assets/${assetId}`, { replace: true });
      window.scrollTo(0, 0);
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyArchive(false);
    }
  }

  const gain = asset ? asset.current_value_paise - asset.invested_paise : 0;
  const owners = asset ? Object.entries(asset.owner_allocations ?? {}) : [];
  const areaSqft = asset ? detailNumber(asset.details, 'area_sqft') : null;
  const ratePaisePerSqft = asset
    ? detailNumber(asset.details, 'rate_paise_per_sqft')
    : null;
  const isRateDrivenRealEstate = Boolean(
    asset &&
      asset.category === 'real_estate' &&
      areaSqft !== null &&
      areaSqft > 0 &&
      ratePaisePerSqft !== null &&
      ratePaisePerSqft > 0,
  );
  const basePrice = asset ? detailNumber(asset.details, 'base_price_paise') : null;
  const registrationCharges = asset ? detailNumber(asset.details, 'registration_paise') : null;
  const brokerageCharges = asset ? detailNumber(asset.details, 'brokerage_paise') : null;
  const metalGrams = asset ? detailNumber(asset.details, 'grams') : null;
  const metalPurity =
    asset && typeof asset.details?.purity === 'string' ? asset.details.purity : null;
  const jewelleryWeight = asset ? detailNumber(asset.details, 'weight_gms') : null;
  const jewelleryMetal =
    asset && typeof asset.details?.metal_type === 'string' ? asset.details.metal_type : null;
  const jewelleryQuality =
    asset && typeof asset.details?.quality === 'string' ? asset.details.quality : null;
  const isMetalAsset = asset ? asset.category === 'gold' || asset.category === 'silver' : false;
  const isJewelleryAsset = asset ? asset.category === 'jewellery' : false;
  const isBusinessAsset = asset ? asset.category === 'business' : false;
  const isInvestmentAsset = asset ? isInvestmentLedgerCategory(asset.category) : false;
  const isStockOrMfAsset = asset
    ? asset.category === 'stocks' || asset.category === 'mutual_funds'
    : false;
  const hasUnitsNav = Boolean(asset?.units && asset?.nav_paise);
  const isDepositAsset = asset ? asset.category === 'fd' || asset.category === 'rd' : false;
  const depositSummary = asset?.deposit_summary ?? null;
  const depositProgressValue = depositSummary
    ? Math.min(100, Math.max(0, Number.parseFloat(depositSummary.progress_pct) || 0))
    : 0;

  const overviewInput: AssetOverviewInput = {
    status: asset?.status ?? 'active',
    isInvestment: isInvestmentAsset,
    isUnitsNavCategory: isStockOrMfAsset,
    isMetal: isMetalAsset,
    isJewellery: isJewelleryAsset,
    isRealEstate: asset?.category === 'real_estate',
    isRateDrivenRealEstate,
    hasDepositSummary: Boolean(depositSummary),
  };
  const overviewGroups = asset ? assetOverviewGroups(overviewInput) : [];
  const availablePanels = asset ? availableAssetPanels(overviewInput) : [];
  const hashId = location.hash.startsWith('#') ? location.hash.slice(1) : '';
  const activePanel = availablePanels.includes(hashId as AssetPanelId)
    ? (hashId as AssetPanelId)
    : null;
  const panelKey = activePanel ?? 'overview';
  const previousPanelRef = useRef<string>(panelKey);

  useEffect(() => {
    if (previousPanelRef.current === panelKey) return;
    const previous = previousPanelRef.current;
    previousPanelRef.current = panelKey;
    window.scrollTo(0, 0);
    if (activePanel) {
      window.requestAnimationFrame(() => {
        detailPanelRef.current?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
      });
    } else if (previous !== 'overview') {
      window.requestAnimationFrame(() => {
        document.getElementById('main-content')?.focus({ preventScroll: true });
      });
    }
  }, [panelKey, activePanel]);

  // Businesses have their own capital-account workspace.
  if (asset?.category === 'business') {
    return <Navigate to={`/businesses/${asset.id}`} replace />;
  }

  const overviewSummaries: Partial<Record<AssetPanelId, string>> = {};
  if (asset) {
    if (asset.category === 'real_estate') {
      overviewSummaries['property-rate'] =
        areaSqft !== null && ratePaisePerSqft !== null && ratePaisePerSqft > 0
          ? `${areaSqft.toLocaleString('en-IN')} sq.ft × ${formatInr(ratePaisePerSqft)}/sq.ft`
          : 'Set the area and current rate per sq.ft.';
    }
    if (depositSummary) {
      overviewSummaries.deposit = `${depositSummary.progress_pct} complete · matures ${formatDate(depositSummary.maturity_on)}`;
    }
    if (isInvestmentAsset) {
      overviewSummaries['units-nav'] = hasUnitsNav
        ? `${asset.units} units × ${formatNavPaiseRupees(asset.nav_paise)}`
        : 'Track quantity and NAV per unit.';
      overviewSummaries['monthly-plan'] =
        asset.monthly_investment_paise > 0
          ? `${formatInr(asset.monthly_investment_paise)} per month`
          : 'Set a fixed monthly contribution.';
    }
  }

  const ASSET_CARD_ICONS: Record<AssetPanelId, typeof IconInfo> = {
    details: IconInfo,
    media: IconFileText,
    edit: IconEdit,
    deposit: IconPiggyBank,
    'property-rate': IconHome,
    valuation: IconTrendingUp,
    purchases: IconCoins,
    sale: IconWallet,
    'investment-statement': IconList,
    'units-nav': IconTrendingUp,
    members: IconUsers,
    'monthly-plan': IconCalendar,
  };

  function renderDetailsPanel(asset: Asset) {
    return (
      <section className="panel detail-section" id="details">
        <h2 className="serif" tabIndex={-1}>
          Asset details
        </h2>
        <p className="panel-intro">
          Key facts, ownership, valuation dates and notes for {asset.name}.
        </p>
        <dl className="kv">
              <div className="kv-row">
                <dt className="muted">Category</dt>
                <dd>{categoryLabel(asset.category)}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Asset class</dt>
                <dd>{assetClassLabel(assetClass(asset))}</dd>
              </div>
              {isMetalAsset && metalGrams !== null && (
                <div className="kv-row">
                  <dt className="muted">Weight</dt>
                  <dd className="fig num">{metalGrams} g</dd>
                </div>
              )}
              {isMetalAsset && metalPurity && (
                <div className="kv-row">
                  <dt className="muted">Purity</dt>
                  <dd>{purityLabel(asset.category, metalPurity)}</dd>
                </div>
              )}
              {isJewelleryAsset && jewelleryMetal && (
                <div className="kv-row">
                  <dt className="muted">Metal type</dt>
                  <dd>{jewelleryMetalLabel(jewelleryMetal)}</dd>
                </div>
              )}
              {isJewelleryAsset && jewelleryMetal && jewelleryQuality && (
                <div className="kv-row">
                  <dt className="muted">Quality</dt>
                  <dd>{jewelleryQualityLabel(jewelleryMetal, jewelleryQuality)}</dd>
                </div>
              )}
              {isJewelleryAsset && jewelleryWeight !== null && (
                <div className="kv-row">
                  <dt className="muted">Weight</dt>
                  <dd className="fig num">{jewelleryWeight} g</dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">{isJewelleryAsset ? 'Buy price' : 'Invested'}</dt>
                <dd className="fig num">
                  {isJewelleryAsset && asset.invested_paise <= 0
                    ? '—'
                    : formatInr(asset.invested_paise)}
                </dd>
              </div>
              {isStockOrMfAsset && hasUnitsNav && (
                <>
                  <div className="kv-row">
                    <dt className="muted">Units</dt>
                    <dd className="fig num">{asset.units}</dd>
                  </div>
                  <div className="kv-row">
                    <dt className="muted">NAV per unit</dt>
                    <dd className="fig num">{formatNavPaiseRupees(asset.nav_paise)}</dd>
                  </div>
                </>
              )}
              <div className="kv-row">
                <dt className="muted">XIRR</dt>
                <dd
                  className={`fig num ${
                    !asset.xirr_pct
                      ? 'muted'
                      : asset.xirr_pct.startsWith('-')
                        ? 'debit'
                        : 'credit'
                  }`}
                  title={
                    asset.xirr_pct
                      ? 'Annualised money-weighted return'
                      : 'Needs a purchase/opening date and at least 30 days of dated history.'
                  }
                >
                  {asset.xirr_pct ?? '—'}
                </dd>
              </div>
              {!isBusinessAsset && (
                <div className="kv-row">
                  <dt className="muted">
                    {isDepositAsset && depositSummary
                      ? 'Value as of'
                      : isInvestmentAsset
                        ? 'Last value update'
                        : isJewelleryAsset
                          ? 'Rate date'
                          : 'Last valued'}
                  </dt>
                  <dd>
                    {isDepositAsset && depositSummary
                      ? depositSummary.status === 'sold'
                        ? 'Sold — no longer accruing'
                        : 'Today (accrues daily)'
                      : asset.valuation_on
                        ? formatDate(asset.valuation_on)
                        : isInvestmentAsset
                          ? 'No value update yet'
                          : isJewelleryAsset
                            ? 'Rate unavailable'
                            : 'Not yet valued'}
                  </dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">Status</dt>
                <dd>
                  <span className="tag">{statusLabel(asset.status)}</span>
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Ownership</dt>
                <dd className="ownership-details">
                  {owners.length > 0 ? (
                    <span>
                      {owners.map(([ownerName, share], index) => (
                        <span key={ownerName}>
                          {index > 0 ? ', ' : ''}
                          <strong>{ownerName}</strong> {share}%
                        </span>
                      ))}
                    </span>
                  ) : (
                    <span className="muted">Unassigned (not allocated to a family member)</span>
                  )}{' '}
                  <button
                    type="button"
                    className="lnk-btn ownership-edit-link"
                    onClick={() => openEdit(true)}
                  >
                    Edit ownership
                  </button>
                </dd>
              </div>
              {asset.notes && (
                <div className="kv-row">
                  <dt className="muted">Notes</dt>
                  <dd>{asset.notes}</dd>
                </div>
              )}
              {asset.category === 'real_estate' && areaSqft !== null && (
                <div className="kv-row">
                  <dt className="muted">Area</dt>
                  <dd className="fig num">{areaSqft.toLocaleString('en-IN')} sq.ft</dd>
                </div>
              )}
              {asset.category === 'real_estate' &&
                ratePaisePerSqft !== null &&
                ratePaisePerSqft > 0 && (
                  <div className="kv-row">
                    <dt className="muted">Current rate</dt>
                    <dd className="fig num">{formatInr(ratePaisePerSqft)}/sq.ft</dd>
                  </div>
                )}
              {isRateDrivenRealEstate && areaSqft !== null && ratePaisePerSqft !== null && (
                <div className="kv-row">
                  <dt className="muted">Rate valuation</dt>
                  <dd className="fig num">
                    {areaSqft.toLocaleString('en-IN')} sq.ft × {formatInr(ratePaisePerSqft)}
                  </dd>
                </div>
              )}
              {asset.category === 'real_estate' && basePrice !== null && (
                <div className="kv-row">
                  <dt className="muted">Property price</dt>
                  <dd className="fig num">{formatInr(basePrice)}</dd>
                </div>
              )}
              {asset.category === 'real_estate' &&
                registrationCharges !== null &&
                registrationCharges > 0 && (
                  <div className="kv-row">
                    <dt className="muted">Registration charges</dt>
                    <dd className="fig num">{formatInr(registrationCharges)}</dd>
                  </div>
                )}
              {asset.category === 'real_estate' && brokerageCharges !== null && brokerageCharges > 0 && (
                <div className="kv-row">
                  <dt className="muted">Brokerage</dt>
                  <dd className="fig num">{formatInr(brokerageCharges)}</dd>
                </div>
              )}
        </dl>
      </section>
    );
  }

  function renderMediaPanel(current: Asset) {
    return (
      <section className="panel detail-section" id="media">
        <h2 className="serif" tabIndex={-1}>
          Media &amp; documents
        </h2>
        <p className="panel-intro">
          Photos and supporting records stay private to your household.
        </p>
        <AssetImages assetId={current.id} canEdit={current.status !== 'sold'} embedded />
        <DocumentsPanel kind="asset" entityId={current.id} embedded />
      </section>
    );
  }

  function renderActivePanel(current: Asset) {
    if (activePanel === 'details') return renderDetailsPanel(current);
    if (activePanel === 'media') return renderMediaPanel(current);
    if (activePanel === 'edit') {
      return (
        <EditAssetForm
          asset={current}
          onSaved={handleSaved}
          onCancel={closeEdit}
          focusOwnership={editFocusOwnership}
        />
      );
    }
    if (activePanel === 'deposit' && depositSummary) {
      return (
<section className="panel deposit-panel" aria-labelledby="deposit-summary-title">
              <div className="deposit-panel-head">
                <div>
                  <h2 className="serif" id="deposit-summary-title">
                    {depositSummary.kind === 'fd' ? 'Fixed deposit summary' : 'Recurring deposit summary'}
                  </h2>
                  <p className="panel-intro">
                    {depositSummary.kind === 'fd'
                      ? 'Interest compounds at the selected frequency until maturity. Current value is the accrued value as of today, capped at maturity value.'
                      : 'Monthly installments earn interest at the selected compounding frequency. Current value includes paid installments plus interest accrued to today, capped at maturity value.'}
                    {depositSummary.payout_frequency === 'periodic' &&
                      ' Periodic payout interest is excluded from the deposit balance.'}
                  </p>
                </div>
                <span className="tag">
                  {depositSummary.status === 'matured'
                    ? 'Matured'
                    : depositSummary.status === 'upcoming'
                      ? 'Upcoming'
                      : depositSummary.status === 'sold'
                        ? 'Sold'
                        : 'Active'}
                </span>
              </div>
              <div className="deposit-progress-row">
                <div
                  className="meter"
                  role="progressbar"
                  aria-label="Deposit term progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(depositProgressValue)}
                  aria-valuetext={depositSummary.progress_pct}
                >
                  <i style={{ width: `${depositProgressValue}%` }} />
                </div>
                <span className="deposit-progress-pct fig">{depositSummary.progress_pct}</span>
              </div>
              <dl className="kv">
                <div className="kv-row">
                  <dt className="muted">
                    {depositSummary.kind === 'fd' ? 'Deposit principal' : 'Monthly installment'}
                  </dt>
                  <dd className="fig num">
                    {formatInr(
                      depositSummary.kind === 'fd'
                        ? (depositSummary.principal_paise ?? 0)
                        : (depositSummary.monthly_installment_paise ?? 0),
                    )}
                  </dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Annual interest rate</dt>
                  <dd className="fig num">{depositSummary.annual_rate_pct}%</dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Start date</dt>
                  <dd>{formatDate(depositSummary.start_on)}</dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Maturity date</dt>
                  <dd>
                    {formatDate(depositSummary.maturity_on)} ({depositSummary.tenure_months}{' '}
                    months)
                  </dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Compounding</dt>
                  <dd>{compoundingLabel(depositSummary.compounding_frequency)}</dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Payout</dt>
                  <dd>{payoutLabel(depositSummary.payout_frequency)}</dd>
                </div>
                {depositSummary.kind === 'rd' && (
                  <>
                    <div className="kv-row">
                      <dt className="muted">Installments paid</dt>
                      <dd className="fig num">
                        {depositSummary.installments_paid ?? 0} of{' '}
                        {depositSummary.installments_total ?? depositSummary.tenure_months}
                      </dd>
                    </div>
                    <div className="kv-row">
                      <dt className="muted">Total committed</dt>
                      <dd className="fig num">
                        {formatInr(depositSummary.total_committed_paise)}
                      </dd>
                    </div>
                  </>
                )}
                <div className="kv-row">
                  <dt className="muted">Maturity value</dt>
                  <dd className="fig num">{formatInr(depositSummary.maturity_value_paise)}</dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">Current accrued value</dt>
                  <dd className="fig num">{formatInr(depositSummary.current_value_paise)}</dd>
                </div>
                <div className="kv-row">
                  <dt className="muted">
                    {depositSummary.payout_frequency === 'periodic'
                      ? 'Interest over term (paid out)'
                      : 'Interest earned to date'}
                  </dt>
                  <dd className="fig num">
                    {formatInr(
                      depositSummary.payout_frequency === 'periodic'
                        ? depositSummary.total_interest_paise
                        : depositSummary.accrued_interest_paise,
                    )}
                  </dd>
                </div>
              </dl>
            </section>
      );
    }
    if (activePanel === 'property-rate') {
      return <RealEstateRatePanel asset={current} onDone={handleDone} />;
    }
    if (activePanel === 'valuation') {
      return <ValuationForm asset={current} onDone={handleDone} />;
    }
    if (activePanel === 'purchases') {
      return <MetalPurchasePanel asset={current} onDone={handleDone} />;
    }
    if (activePanel === 'sale') {
      return <DisposalForm asset={current} onDone={handleDone} />;
    }
    if (activePanel === 'investment-statement') {
      return (
        <InvestmentPanel
          asset={current}
          active={current.status === 'active'}
          onAssetChanged={reload}
          view="statement"
        />
      );
    }
    if (activePanel === 'units-nav') {
      return (
        <InvestmentPanel
          asset={current}
          active={current.status === 'active'}
          onAssetChanged={reload}
          view="units-nav"
        />
      );
    }
    if (activePanel === 'members') {
      return (
        <InvestmentPanel
          asset={current}
          active={current.status === 'active'}
          onAssetChanged={reload}
          view="members"
        />
      );
    }
    if (activePanel === 'monthly-plan') {
      return (
        <InvestmentPanel
          asset={current}
          active={current.status === 'active'}
          onAssetChanged={reload}
          view="monthly"
        />
      );
    }
    return null;
  }

  return (
    <div className="page detail-page">
      <PageHead
        title={asset?.name ?? 'Asset'}
        sub={asset ? `${categoryLabel(asset.category)}, ${statusLabel(asset.status)}` : undefined}
        back={
          activePanel
            ? { to: `/assets/${assetId}`, label: 'Asset overview' }
            : { to: '/assets', label: 'Back to assets' }
        }
        actions={
          asset ? (
            <>
              {activePanel !== 'edit' && (
                <button
                  ref={editButtonRef}
                  type="button"
                  className="btn-quiet"
                  onClick={() => openEdit(false)}
                >
                  Edit asset
                </button>
              )}
              {asset.status === 'active' && (
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => {
                    setEditFocusOwnership(false);
                    setNotice(null);
                    setActionError(null);
                    setConfirmRemove(true);
                  }}
                >
                  Archive
                </button>
              )}
              {asset.status === 'archived' && (
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => void changeStatus('active')}
                  disabled={busyArchive}
                >
                  {busyArchive ? 'Restoring…' : 'Restore'}
                </button>
              )}
            </>
          ) : undefined
        }
      />

      {notice && <Notice>{notice}</Notice>}
      {actionError && <ErrorNote message={actionError} />}

      {confirmRemove && asset && (
        <section
          className="panel confirm-panel"
          role="group"
          aria-labelledby="archive-asset-heading"
        >
          <h2 id="archive-asset-heading" className="serif">
            Archive {asset.name}?
          </h2>
          <p className="panel-intro">
            This moves the asset to Archived and stops counting it towards net worth. Its details,
            valuation history and documents are preserved, and you can restore it any time from the
            Archived tab. To record a sale instead, use “Record sale”.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn-outline"
              onClick={() => void changeStatus('archived')}
              disabled={busyArchive}
            >
              {busyArchive ? 'Archiving…' : 'Archive asset'}
            </button>
            <button
              ref={cancelArchiveRef}
              type="button"
              className="btn-quiet"
              onClick={() => setConfirmRemove(false)}
              disabled={busyArchive}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {loading && !asset && !error && <Loading label="Loading asset…" />}

      {error && (
        <div className="section section-flush">
          <ErrorBlock message={error} onRetry={reload} />
        </div>
      )}

      {asset && (
        <>
          <section className="section detail-summary detail-hero" aria-label="Asset summary">
    <div className="detail-figure">
      <p className="label muted">
        {isBusinessAsset ? 'Capital balance' : 'Current value'}
      </p>
      <p className="detail-big serif fig">
        {asset.current_value_available ? (
          <Money value={formatInr(asset.current_value_paise)} />
        ) : (
          'Unavailable'
        )}
      </p>
      {asset.status === 'active' &&
        (isJewelleryAsset && !asset.current_value_available ? (
          <p className="detail-change debit">
            {asset.valuation_message ??
              'Metal rate unavailable. Refresh live metal rates or save a manual override in Settings.'}
          </p>
        ) : isJewelleryAsset && asset.invested_paise <= 0 ? (
          <p className="detail-change muted">
            Live value from weight, quality and metal rates. Add a buy price to track gain
            or loss.
          </p>
        ) : isBusinessAsset ? (
          <p className="detail-change muted">
            Capital currently in the business — investments + reinvested profit −
            withdrawals
          </p>
        ) : isDepositAsset && depositSummary ? (
          <p
            className={`detail-change ${
              depositSummary.status === 'sold'
                ? 'muted'
                : depositSummary.accrued_interest_paise > 0
                  ? 'credit'
                  : 'muted'
            }`}
          >
            {depositSummary.status === 'sold'
              ? 'Sold — current value excluded from net worth'
              : depositSummary.status === 'matured'
                ? `Matured on ${formatDate(depositSummary.maturity_on)}`
                : depositSummary.payout_frequency === 'periodic'
                  ? `Interest paid out periodically · matures ${formatDate(depositSummary.maturity_on)}`
                  : `Accrued interest ${formatInr(depositSummary.accrued_interest_paise)} · matures ${formatDate(depositSummary.maturity_on)}`}
          </p>
        ) : isInvestmentAsset ? (
          <p
            className={`detail-change ${
              gain > 0 ? 'credit' : gain < 0 ? 'debit' : 'muted'
            }`}
          >
            {gain === 0
              ? 'At cost of the remaining investment'
              : gain > 0
                ? `Unrealised gain ${formatInr(gain)} on remaining cost`
                : `Unrealised loss ${formatInr(Math.abs(gain))} on remaining cost`}
          </p>
        ) : (
          <p
            className={`detail-change ${
              gain > 0 ? 'credit' : gain < 0 ? 'debit' : 'muted'
            }`}
          >
            {gain === 0
              ? 'Worth the same as invested'
              : gain > 0
                ? `Up ${formatInr(gain)} since purchase`
                : `Down ${formatInr(Math.abs(gain))} since purchase`}
          </p>
        ))}
    </div>
            <dl className="kv detail-hero-kv">
              <div className="kv-row">
                <dt className="muted">Category</dt>
                <dd>
                  {categoryLabel(asset.category)} · {assetClassLabel(assetClass(asset))}
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">{isJewelleryAsset ? 'Buy price' : 'Invested'}</dt>
                <dd className="fig num">
                  {isJewelleryAsset && asset.invested_paise <= 0
                    ? '—'
                    : formatInr(asset.invested_paise)}
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">XIRR</dt>
                <dd
                  className={`fig num ${
                    !asset.xirr_pct
                      ? 'muted'
                      : asset.xirr_pct.startsWith('-')
                        ? 'debit'
                        : 'credit'
                  }`}
                  title={
                    asset.xirr_pct
                      ? 'Annualised money-weighted return'
                      : 'Needs a purchase/opening date and at least 30 days of dated history.'
                  }
                >
                  {asset.xirr_pct ?? '—'}
                </dd>
              </div>
              {!isBusinessAsset && (
                <div className="kv-row">
                  <dt className="muted">
                    {isDepositAsset && depositSummary
                      ? 'Value as of'
                      : isInvestmentAsset
                        ? 'Last value update'
                        : isJewelleryAsset
                          ? 'Rate date'
                          : 'Last valued'}
                  </dt>
                  <dd>
                    {isDepositAsset && depositSummary
                      ? depositSummary.status === 'sold'
                        ? 'Sold — no longer accruing'
                        : 'Today (accrues daily)'
                      : asset.valuation_on
                        ? formatDate(asset.valuation_on)
                        : isInvestmentAsset
                          ? 'No value update yet'
                          : isJewelleryAsset
                            ? 'Rate unavailable'
                            : 'Not yet valued'}
                  </dd>
                </div>
              )}
              <div className="kv-row">
                <dt className="muted">Status</dt>
                <dd>
                  <span className="tag">{statusLabel(asset.status)}</span>
                </dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Ownership</dt>
                <dd className="ownership-summary">
                  {owners.length > 0 ? (
                    <span>
                      {owners.map(([ownerName, share], index) => (
                        <span key={ownerName}>
                          {index > 0 ? ', ' : ''}
                          <strong>{ownerName}</strong> {share}%
                        </span>
                      ))}
                    </span>
                  ) : (
                    <span className="muted">Unassigned (not allocated to a family member)</span>
                  )}{' '}
                  <button
                    type="button"
                    className="lnk-btn ownership-edit-link"
                    onClick={() => openEdit(true)}
                  >
                    Edit ownership
                  </button>
                </dd>
              </div>
            </dl>
          </section>

          {asset.valuation_stale && (
            <div className="state-note stale-note">
              <StaleValuationBadge
                stale={asset.valuation_stale}
                ageDays={asset.valuation_age_days}
                valuationOn={asset.valuation_on}
              />
              <p className="stale-note-hint">
                {isInvestmentAsset
                  ? hasUnitsNav
                    ? 'Open Units & NAV to refresh the valuation.'
                    : 'Open the investment statement to record a value update.'
                  : isMetalAsset || isJewelleryAsset
                    ? 'Refresh live metal rates in Settings to revalue this holding.'
                    : isRateDrivenRealEstate
                      ? 'Open Property rate to refresh its valuation.'
                      : 'Open Update valuation to bring it up to date.'}
              </p>
            </div>
          )}

          {asset.status === 'sold' && (
            <p className="state-note">
              This asset is sold. Its current value is ₹0 and it no longer counts towards net
              worth.
            </p>
          )}

          {asset.status === 'archived' && (
            <p className="state-note">
              This asset is archived. It does not count towards net worth.
            </p>
          )}

          {activePanel ? (
            <div className="detail-panel" ref={detailPanelRef}>
              {renderActivePanel(asset)}
            </div>
          ) : (
            <div className="detail-overview">
              {overviewGroups.map((group) => (
                <section
                  key={group.id}
                  className="settings-group detail-group"
                  aria-labelledby={`asset-group-${group.id}`}
                >
                  <div className="settings-group-head">
                    <h2 id={`asset-group-${group.id}`} className="settings-group-title">
                      {group.label}
                    </h2>
                    <p className="settings-group-desc">{group.description}</p>
                  </div>
                  <div className="settings-card-grid detail-card-grid">
                    {group.cards.map((card) => {
                      const Icon = ASSET_CARD_ICONS[card.id];
                      const meta = ASSET_PANEL_META[card.id];
                      return (
                        <Link
                          key={card.id}
                          to={`/assets/${asset.id}#${card.id}`}
                          className="settings-card detail-card"
                        >
                          <span className="settings-card-top">
                            <span className="settings-card-icon" aria-hidden="true">
                              <Icon size={19} />
                            </span>
                            <span className="settings-card-title">{meta.label}</span>
                            <IconChevronRight size={18} className="settings-card-arrow" />
                          </span>
                          <span className="settings-card-summary">
                            {overviewSummaries[card.id] ?? meta.summary}
                          </span>
                          <span className="settings-card-action">{meta.action}</span>
                        </Link>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

interface MetalPurchaseRow {
  id?: number;
  on?: string | null;
  grams?: number | string;
  amount_paise?: number;
  note?: string | null;
}

function metalPurchaseRows(asset: Asset): { rows: MetalPurchaseRow[]; stored: boolean } {
  const raw = asset.details?.metal_purchases;
  if (Array.isArray(raw) && raw.length > 0) {
    return {
      rows: raw.filter(
        (item): item is MetalPurchaseRow => Boolean(item) && typeof item === 'object',
      ),
      stored: true,
    };
  }
  const grams = asset.details?.grams;
  if (grams !== undefined && grams !== null) {
    return {
      rows: [
        {
          id: 0,
          on: asset.acquired_on,
          grams: Number(grams),
          amount_paise: asset.invested_paise,
          note: 'Opening holding',
        },
      ],
      stored: false,
    };
  }
  return { rows: [], stored: false };
}

function MetalPurchasePanel({
  asset,
  onDone,
}: {
  asset: Asset;
  onDone: (message: string) => void;
}) {
  const { rows, stored } = metalPurchaseRows(asset);
  const [purchaseDate, setPurchaseDate] = useState(todayISO());
  const [grams, setGrams] = useState('');
  const [amount, setAmount] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removingId, setRemovingId] = useState<number | null>(null);
  const metalName = asset.category === 'silver' ? 'silver' : 'gold';
  const totalGrams = rows.reduce((sum, row) => sum + Number(row.grams ?? 0), 0);
  const totalInvested = rows.reduce((sum, row) => sum + Number(row.amount_paise ?? 0), 0);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const gramsText = grams.trim();
    if (!/^\d+(\.\d{1,3})?$/.test(gramsText) || Number(gramsText) <= 0) {
      setError('Enter the weight in grams, for example 2.5.');
      return;
    }
    const amountPaise = rupeesToPaise(amount);
    if (amountPaise === null || amountPaise <= 0) {
      setError('Enter the amount paid in rupees, for example 15000.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.addMetalPurchase(asset.id, {
        grams: gramsText,
        amount_paise: amountPaise,
        ...(purchaseDate ? { on: purchaseDate } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const addedGrams = gramsText;
      setGrams('');
      setAmount('');
      setNote('');
      setPurchaseDate(todayISO());
      onDone(`Purchase of ${addedGrams} g ${metalName} added.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(row: MetalPurchaseRow) {
    if (removingId !== null || typeof row.id !== 'number') return;
    setRemovingId(row.id);
    setError(null);
    try {
      await api.removeMetalPurchase(asset.id, row.id);
      onDone('Purchase removed. Holdings and XIRR were recalculated.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRemovingId(null);
    }
  }

  return (
    <section className="panel metal-purchase-panel">
      <h2 className="serif">Accumulate {metalName}</h2>
      <p className="panel-intro">
        Add every purchase — monthly buys, coins or jewellery. Total grams and invested cost
        update from the lots below; current value uses the latest {metalName} rate and XIRR
        uses each purchase date and amount.
      </p>

      {rows.length === 0 ? (
        <EmptyState title={`No ${metalName} purchases yet`}>
          Add the first purchase below to start tracking grams and XIRR.
        </EmptyState>
      ) : (
        <div
          className="table-scroll metal-purchases-wrap"
          role="region"
          aria-label={`${metalName} purchases`}
          tabIndex={0}
        >
          <table className="data-table metal-purchases-table">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col" className="num">Grams</th>
                <th scope="col" className="num">Amount paid</th>
                <th scope="col">Note</th>
                {stored && rows.length > 1 && (
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const rowId = typeof row.id === 'number' ? row.id : index;
                return (
                  <tr key={rowId}>
                    <td className="fig">
                      {row.on ? formatShortDate(row.on) : <span className="muted">Not set</span>}
                    </td>
                    <td className="num fig">{Number(row.grams ?? 0)} g</td>
                    <td className="num fig strong">{formatInr(Number(row.amount_paise ?? 0))}</td>
                    <td className="muted">{row.note || '—'}</td>
                    {stored && rows.length > 1 && (
                      <td className="cell-action">
                        <button
                          type="button"
                          className="lnk-btn"
                          onClick={() => void handleRemove(row)}
                          disabled={removingId !== null}
                        >
                          {removingId === row.id ? 'Removing…' : 'Remove'}
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <p className="hint metal-purchase-total">
        Total holding <strong className="fig">{totalGrams} g</strong> · Invested{' '}
        <strong className="fig">{formatInr(totalInvested)}</strong>
      </p>

      <form className="form metal-purchase-form" onSubmit={handleSubmit} noValidate>
        <h3 className="form-subhead">Add purchase</h3>
        <div className="form-grid form-grid-2">
          <Field label="Purchase date" htmlFor="metal-purchase-date">
            <input
              id="metal-purchase-date"
              className="input"
              type="date"
              value={purchaseDate}
              onChange={(event) => setPurchaseDate(event.target.value)}
            />
          </Field>
          <Field label="Weight (grams)" htmlFor="metal-purchase-grams">
            <input
              id="metal-purchase-grams"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={grams}
              onChange={(event) => setGrams(event.target.value)}
              placeholder="e.g. 2.5"
              autoComplete="off"
            />
          </Field>
          <Field label="Amount paid (₹)" htmlFor="metal-purchase-amount">
            <input
              id="metal-purchase-amount"
              className="input fig"
              type="text"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="e.g. 15000"
              autoComplete="off"
            />
          </Field>
          <Field label="Note" htmlFor="metal-purchase-note" hint="Optional.">
            <input
              id="metal-purchase-note"
              className="input"
              type="text"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="e.g. Monthly gold buy"
              autoComplete="off"
            />
          </Field>
        </div>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Adding purchase…' : 'Add purchase'}
          </button>
        </div>
      </form>
    </section>
  );
}

function RealEstateRatePanel({
  asset,
  onDone,
}: {
  asset: Asset;
  onDone: (message: string) => void;
}) {
  const area = detailNumber(asset.details, 'area_sqft');
  const currentRate = detailNumber(asset.details, 'rate_paise_per_sqft');
  const history = parseRateHistory(asset.details?.rate_history);
  const today = todayKolkata();
  const [rate, setRate] = useState(() =>
    currentRate !== null && currentRate > 0 ? paiseToRupeesInput(currentRate) : '',
  );
  const [effectiveOn, setEffectiveOn] = useState(today);
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setRate(currentRate !== null && currentRate > 0 ? paiseToRupeesInput(currentRate) : '');
  }, [currentRate]);

  const hasArea = area !== null && area > 0;
  const parsedRate = parseRatePaise(rate, rupeesToPaise);
  const previewValue =
    hasArea && parsedRate !== null ? realEstateValuePaise(String(area), parsedRate) : null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!hasArea) {
      setError('Add the area in sq.ft via Edit asset before setting a rate.');
      return;
    }
    if (parsedRate === null) {
      setError('Enter the current rate in rupees per sq.ft, for example 5000.');
      return;
    }
    if (!effectiveOn) {
      setError('Choose the date this rate applies from.');
      return;
    }
    if (effectiveOn > today) {
      setError('Rate date cannot be in the future.');
      return;
    }
    if (previewValue === null) {
      setError('Area × rate is too large; check the area and current rate.');
      return;
    }
    const noteText = note.trim();
    if (noteText.length > 200) {
      setError('Rate note must be 200 characters or fewer.');
      return;
    }
    if (!canUpsertRateHistory(history, effectiveOn)) {
      setError(
        `Rate history is limited to ${MAX_RATE_HISTORY_ENTRIES} entries; update an existing dated rate instead.`,
      );
      return;
    }
    const nextHistory = upsertRateHistory(history, {
      on: effectiveOn,
      rate_paise_per_sqft: parsedRate,
      ...(noteText ? { note: noteText } : {}),
    });
    const details = {
      rate_paise_per_sqft: parsedRate,
      rate_history: nextHistory,
    };
    const rateChanged = currentRate === null || currentRate !== parsedRate;
    const dateChanged = effectiveOn !== (asset.valuation_on ?? today);
    const body: AssetUpdateInput = { details };
    if (rateChanged || dateChanged) body.valuation_on = effectiveOn;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateAsset(asset.id, body);
      setRate(paiseToRupeesInput(parsedRate));
      setEffectiveOn(today);
      setNote('');
      onDone(
        `Rate updated to ${formatInr(parsedRate)}/sq.ft — ${updated.name} valued at ${formatInr(updated.current_value_paise)}.`,
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Property rate</h2>
      <p className="panel-intro">
        {hasArea
          ? `Current value is calculated from area × rate. ${
              currentRate !== null && currentRate > 0
                ? `${area.toLocaleString('en-IN')} sq.ft × ${formatInr(currentRate)}/sq.ft = ${formatInr(asset.current_value_paise)}.`
                : `Enter a rate per sq.ft to value the ${area.toLocaleString('en-IN')} sq.ft area.`
            }`
          : 'Add the area in sq.ft via Edit asset to value this property from a rate per sq.ft. Its current value stays manual until both area and rate are set.'}
      </p>
      {hasArea && (
        <form className="form" onSubmit={handleSubmit} noValidate>
          <div className="form-grid form-grid-2">
            <Field
              label="Current rate (₹ per sq.ft)"
              htmlFor="real-estate-rate"
              hint={
                previewValue !== null
                  ? `Area × rate = ${formatInr(previewValue)}`
                  : 'Positive rupees per sq.ft.'
              }
            >
              <input
                id="real-estate-rate"
                className="input fig"
                type="text"
                inputMode="decimal"
                value={rate}
                onChange={(event) => setRate(event.target.value)}
                placeholder="e.g. 5000"
                autoComplete="off"
              />
            </Field>
            <Field
              label="Rate date"
              htmlFor="real-estate-rate-date"
              hint="The dated rate history entry and valuation date use this date."
            >
              <input
                id="real-estate-rate-date"
                className="input"
                type="date"
                max={today}
                value={effectiveOn}
                onChange={(event) => setEffectiveOn(event.target.value)}
              />
            </Field>
            <Field
              label="Rate note"
              htmlFor="real-estate-rate-note"
              hint="Optional, up to 200 characters."
              className="span-2"
            >
              <input
                id="real-estate-rate-note"
                className="input"
                type="text"
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder="e.g. Broker quote"
                maxLength={200}
                autoComplete="off"
              />
            </Field>
          </div>
          {error && <ErrorNote message={error} />}
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy}>
              {busy ? 'Updating rate…' : 'Update rate'}
            </button>
          </div>
        </form>
      )}
      <h3 className="rate-history-title">Rate history</h3>
      {history.length > 0 ? (
        <ul className="rate-history-list">
          {[...history].reverse().map((entry) => (
            <li key={entry.on} className="rate-history-row">
              <span className="muted">{formatDate(entry.on)}</span>
              <span className="fig num rate-history-rate">
                {formatInr(entry.rate_paise_per_sqft)}/sq.ft
              </span>
              {entry.note && <span className="rate-history-note muted">{entry.note}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="hint">
          No dated rate history yet. Updating the rate adds an entry automatically.
        </p>
      )}
    </section>
  );
}

function ValuationForm({ asset, onDone }: { asset: Asset; onDone: (message: string) => void }) {
  const [value, setValue] = useState('');
  const [valuedOn, setValuedOn] = useState(todayISO());
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const paise = rupeesToPaise(value);
    if (paise === null || paise < 0) {
      setError('Enter the new value in rupees, for example 650000.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.addValuation(asset.id, {
        value_paise: paise,
        ...(valuedOn ? { on: valuedOn } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      setValue('');
      setNote('');
      setValuedOn(todayISO());
      onDone(`Valuation updated to ${formatInr(paise)}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Update valuation</h2>
      <p className="panel-intro">
        Record what this asset is worth today. The latest valuation sets its current value.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="New value (₹)" htmlFor="valuation-value" hint={`Current value is ${formatInr(asset.current_value_paise)}.`}>
          <input
            id="valuation-value"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder="e.g. 650000"
            autoComplete="off"
          />
        </Field>
        <Field label="Valued on" htmlFor="valuation-date">
          <input
            id="valuation-date"
            className="input"
            type="date"
            value={valuedOn}
            onChange={(event) => setValuedOn(event.target.value)}
          />
        </Field>
        <Field label="Note" htmlFor="valuation-note">
          <input
            id="valuation-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional, e.g. agent estimate"
            autoComplete="off"
          />
        </Field>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Updating value…' : 'Update value'}
          </button>
        </div>
      </form>
    </section>
  );
}

function DisposalForm({ asset, onDone }: { asset: Asset; onDone: (message: string) => void }) {
  const [proceeds, setProceeds] = useState('');
  const [expenses, setExpenses] = useState('');
  const [soldOn, setSoldOn] = useState(todayISO());
  const [note, setNote] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const proceedsPaise = proceeds.trim() === '' ? null : rupeesToPaise(proceeds);
    if (proceedsPaise === null || proceedsPaise < 0) {
      setError('Enter the sale proceeds in rupees, for example 1200000.');
      return;
    }
    const expensesPaise = expenses.trim() === '' ? 0 : rupeesToPaise(expenses);
    if (expensesPaise === null || expensesPaise < 0) {
      setError('Enter selling expenses in rupees, or leave the field blank.');
      return;
    }
    if (!confirmed) {
      setError('Tick the confirmation to record the sale.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.disposeAsset(asset.id, {
        proceeds_paise: proceedsPaise,
        expenses_paise: expensesPaise,
        ...(soldOn ? { on: soldOn } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const gain = proceedsPaise - expensesPaise - result.cost_basis_paise;
      if (gain > 0) {
        onDone(`Sale recorded. Realised gain of ${formatInr(gain)}.`);
      } else if (gain < 0) {
        onDone(`Sale recorded. Realised loss of ${formatInr(Math.abs(gain))}.`);
      } else {
        onDone('Sale recorded at cost.');
      }
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Record sale</h2>
      <p className="panel-intro">
        Selling closes this asset. Its value becomes ₹0 and it stops counting towards net worth.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="Sale proceeds (₹)" htmlFor="disposal-proceeds">
          <input
            id="disposal-proceeds"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={proceeds}
            onChange={(event) => setProceeds(event.target.value)}
            placeholder="e.g. 1200000"
            autoComplete="off"
          />
        </Field>
        <Field label="Selling expenses (₹)" htmlFor="disposal-expenses" hint="Optional. Brokerage, fees and similar costs.">
          <input
            id="disposal-expenses"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={expenses}
            onChange={(event) => setExpenses(event.target.value)}
            placeholder="0"
            autoComplete="off"
          />
        </Field>
        <Field label="Sale date" htmlFor="disposal-date">
          <input
            id="disposal-date"
            className="input"
            type="date"
            value={soldOn}
            onChange={(event) => setSoldOn(event.target.value)}
          />
        </Field>
        <Field label="Note" htmlFor="disposal-note">
          <input
            id="disposal-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        <label className="check">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          <span>I understand this marks the asset as sold and removes it from net worth.</span>
        </label>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn-quiet" disabled={busy}>
            {busy ? 'Recording sale…' : 'Record sale'}
          </button>
        </div>
      </form>
    </section>
  );
}

const ALL_MEMBERS = '__all__';
const UNASSIGNED_MEMBER = '__unassigned__';

function businessKindLabel(kind: BusinessTransactionKind): string {
  if (kind === 'investment') return 'Investment';
  if (kind === 'profit') return 'Profit earned';
  return 'Capital withdrawal';
}

function businessCapitalEffect(item: BusinessTransaction): number {
  if (item.kind === 'investment') return item.amount_paise;
  if (item.kind === 'profit') return item.reinvested_paise;
  return -item.amount_paise;
}

function businessProfitTaken(item: BusinessTransaction): number {
  return item.kind === 'profit' ? item.amount_paise - item.reinvested_paise : 0;
}

function businessMonthLabel(month: string): string {
  const [year, monthNumber] = month.split('-').map(Number);
  if (!year || !monthNumber) return month;
  return new Date(year, monthNumber - 1, 1).toLocaleDateString('en-IN', {
    month: 'short',
    year: 'numeric',
  });
}

function parseBusinessEntry(
  kind: BusinessTransactionKind,
  amountInput: string,
  reinvestedInput: string,
): { amountPaise: number; reinvestedPaise: number } | { error: string } {
  const amountPaise = rupeesToPaise(amountInput);
  if (amountPaise === null || amountPaise <= 0) {
    return {
      error:
        kind === 'profit'
          ? 'Enter the total profit in rupees, for example 200000.'
          : kind === 'capital_withdrawal'
            ? 'Enter the withdrawal amount in rupees, for example 50000.'
            : 'Enter the investment amount in rupees, for example 1000000.',
    };
  }
  let reinvestedPaise = 0;
  if (kind === 'profit' && reinvestedInput.trim() !== '') {
    const parsed = rupeesToPaise(reinvestedInput);
    if (parsed === null || parsed < 0) {
      return { error: 'Enter the reinvested amount in rupees, or leave it blank for 0.' };
    }
    reinvestedPaise = parsed;
  }
  if (reinvestedPaise > amountPaise) {
    return { error: 'Reinvested amount cannot be more than the total profit.' };
  }
  return { amountPaise, reinvestedPaise };
}

function BusinessPanel({
  asset,
  active,
  onAssetChanged,
}: {
  asset: Asset;
  active: boolean;
  onAssetChanged: () => void;
}) {
  const {
    data: summary,
    loading,
    error,
    reload,
  } = useApi<BusinessSummary>(() => api.getBusinessSummary(asset.id), [asset.id]);
  const { data: owners } = useApi(() => api.listOwners(), []);
  const [kind, setKind] = useState<BusinessTransactionKind>('investment');
  const [member, setMember] = useState('');
  const [amount, setAmount] = useState('');
  const [reinvested, setReinvested] = useState('');
  const [onDate, setOnDate] = useState(todayISO());
  const [note, setNote] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [formNotice, setFormNotice] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editingTxn, setEditingTxn] = useState<BusinessTransaction | null>(null);
  const [editKind, setEditKind] = useState<BusinessTransactionKind>('investment');
  const [editOwner, setEditOwner] = useState('');
  const [editAmount, setEditAmount] = useState('');
  const [editReinvested, setEditReinvested] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editNote, setEditNote] = useState('');
  const [editError, setEditError] = useState<string | null>(null);
  const [editBusy, setEditBusy] = useState(false);
  const [confirmTxnId, setConfirmTxnId] = useState<number | null>(null);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [memberFilter, setMemberFilter] = useState(ALL_MEMBERS);
  const [typeFilter, setTypeFilter] = useState<'all' | BusinessTransactionKind>('all');
  const [monthFilter, setMonthFilter] = useState('all');

  const activeOwnerOptions = (owners ?? []).filter((owner) => owner.active);
  const editOwnerOptions = [...activeOwnerOptions];
  if (editOwner && !editOwnerOptions.some((owner) => owner.name === editOwner)) {
    editOwnerOptions.push({ id: -1, name: editOwner, active: false });
  }

  // Statement filter members: active owners plus anyone present in the ledger.
  const statementOwners: string[] = [];
  for (const owner of activeOwnerOptions) {
    if (!statementOwners.includes(owner.name)) statementOwners.push(owner.name);
  }
  for (const row of summary?.by_owner ?? []) {
    if (row.owner && !statementOwners.includes(row.owner)) statementOwners.push(row.owner);
  }
  const hasUnassigned = (summary?.by_owner ?? []).some((row) => row.owner === null);
  const monthOptions = Array.from(
    new Set((summary?.transactions ?? []).map((item) => item.on.slice(0, 7))),
  )
    .sort()
    .reverse();

  // Running capital balance computed chronologically within the selected member scope
  // (before type/month filters), so "Balance after" is the true capital balance.
  let runningBalance = 0;
  const scopedRows: Array<{ item: BusinessTransaction; balanceAfter: number }> = [];
  for (const item of summary?.transactions ?? []) {
    if (memberFilter !== ALL_MEMBERS) {
      const key = item.owner ?? UNASSIGNED_MEMBER;
      if (key !== memberFilter) continue;
    }
    runningBalance += businessCapitalEffect(item);
    scopedRows.push({ item, balanceAfter: runningBalance });
  }
  const statementRows = scopedRows
    .filter(
      ({ item }) =>
        (typeFilter === 'all' || item.kind === typeFilter) &&
        (monthFilter === 'all' || item.on.slice(0, 7) === monthFilter),
    )
    .slice()
    .reverse();
  const memberRow = (summary?.by_owner ?? []).find(
    (row) => (row.owner ?? UNASSIGNED_MEMBER) === memberFilter,
  );
  const filtersActive =
    memberFilter !== ALL_MEMBERS || typeFilter !== 'all' || monthFilter !== 'all';

  function resetFilters() {
    setMemberFilter(ALL_MEMBERS);
    setTypeFilter('all');
    setMonthFilter('all');
  }

  function showMemberStatement(owner: string | null) {
    setMemberFilter(owner ?? UNASSIGNED_MEMBER);
    setTypeFilter('all');
    setMonthFilter('all');
    window.setTimeout(() => {
      document
        .getElementById('business-statement')
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 0);
  }

  function changeKind(next: BusinessTransactionKind) {
    setKind(next);
    if (next !== 'profit') setReinvested('');
    setFormError(null);
    setFormNotice(null);
  }

  function startEdit(item: BusinessTransaction) {
    setNotice(null);
    setConfirmTxnId(null);
    setEditError(null);
    setEditingTxn(item);
    setEditKind(item.kind);
    setEditOwner(item.owner ?? '');
    setEditAmount(paiseToRupeesInput(item.amount_paise));
    setEditReinvested(
      item.kind === 'profit' && item.reinvested_paise > 0
        ? paiseToRupeesInput(item.reinvested_paise)
        : '',
    );
    setEditDate(item.on);
    setEditNote(item.note ?? '');
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingTxn || editBusy) return;
    const parsed = parseBusinessEntry(editKind, editAmount, editReinvested);
    if ('error' in parsed) {
      setEditError(parsed.error);
      return;
    }
    setEditBusy(true);
    setEditError(null);
    setNotice(null);
    try {
      await api.updateBusinessTransaction(asset.id, editingTxn.id, {
        kind: editKind,
        amount_paise: parsed.amountPaise,
        reinvested_paise: editKind === 'profit' ? parsed.reinvestedPaise : 0,
        owner: editOwner || null,
        ...(editDate ? { on: editDate } : {}),
        note: editNote.trim(),
      });
      setNotice('Ledger entry updated.');
      setEditingTxn(null);
      reload();
      onAssetChanged();
    } catch (err) {
      setEditError(errorMessage(err));
    } finally {
      setEditBusy(false);
    }
  }

  async function removeTxn(item: BusinessTransaction) {
    if (rowBusy !== null) return;
    setRowBusy(item.id);
    setNotice(null);
    setEditError(null);
    try {
      await api.removeBusinessTransaction(asset.id, item.id);
      setConfirmTxnId(null);
      if (editingTxn?.id === item.id) setEditingTxn(null);
      setNotice('Ledger entry removed. Capital, profit and returns were recalculated.');
      reload();
      onAssetChanged();
    } catch (err) {
      setEditError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setFormNotice(null);
    setNotice(null);
    const parsed = parseBusinessEntry(kind, amount, reinvested);
    if ('error' in parsed) {
      setFormError(parsed.error);
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      await api.addBusinessTransaction(asset.id, {
        kind,
        amount_paise: parsed.amountPaise,
        reinvested_paise: kind === 'profit' ? parsed.reinvestedPaise : 0,
        owner: member || null,
        ...(onDate ? { on: onDate } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const ownerLabel = member || 'Unassigned';
      let message: string;
      if (kind === 'investment') {
        message = `Investment of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} in ${asset.name}.`;
      } else if (kind === 'profit') {
        message = `Profit of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} — ${formatInr(parsed.reinvestedPaise)} reinvested, ${formatInr(parsed.amountPaise - parsed.reinvestedPaise)} taken out.`;
      } else {
        message = `Capital withdrawal of ${formatInr(parsed.amountPaise)} recorded for ${ownerLabel} from ${asset.name}.`;
      }
      setAmount('');
      setReinvested('');
      setNote('');
      setFormNotice(message);
      reload();
      onAssetChanged();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const addAmountPaise = rupeesToPaise(amount);
  const addReinvestedPaise = reinvested.trim() === '' ? 0 : rupeesToPaise(reinvested);
  const addTakenPaise =
    kind === 'profit' &&
    addAmountPaise !== null &&
    addReinvestedPaise !== null &&
    addReinvestedPaise <= addAmountPaise
      ? addAmountPaise - addReinvestedPaise
      : null;

  const editAmountPaise = rupeesToPaise(editAmount);
  const editReinvestedPaise = editReinvested.trim() === '' ? 0 : rupeesToPaise(editReinvested);
  const editTakenPaise =
    editKind === 'profit' &&
    editAmountPaise !== null &&
    editReinvestedPaise !== null &&
    editReinvestedPaise <= editAmountPaise
      ? editAmountPaise - editReinvestedPaise
      : null;

  return (
    <section className="section">
      <h2 className="serif">Business capital account</h2>

      {loading && !summary && <Loading label="Loading business activity…" />}
      {error && <ErrorBlock message={error} onRetry={reload} />}

      {summary && (
        <>
          <div className="stat-strip">
            <div className="stat">
              <div className="stat-fig serif fig">{formatInr(summary.capital_balance_paise)}</div>
              <p className="stat-caption muted">capital balance — value in net worth</p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig credit">
                {formatInr(summary.total_profit_paise)}
              </div>
              <p className="stat-caption muted">profit earned to date</p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{summary.xirr_pct ?? '—'}</div>
              <p className="stat-caption muted">XIRR — annualised, money-weighted</p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{summary.simple_return_pct ?? '—'}</div>
              <p className="stat-caption muted">simple return — profit ÷ invested</p>
            </div>
          </div>
          <p className="hint business-tally">
            Invested {formatInr(summary.total_invested_paise)} · reinvested profit{' '}
            {formatInr(summary.total_reinvested_paise)} · withdrawn{' '}
            {formatInr(summary.total_withdrawn_paise)} · profit taken out{' '}
            {formatInr(summary.total_profit_taken_paise)}
          </p>
          {notice && <Notice>{notice}</Notice>}

          <div id="business-statement" className="statement-head">
            <h3 className="serif form-subhead">Statement</h3>
            <span className="muted statement-caption">
              Newest first · shared by all members · balance after each entry
            </span>
          </div>

          <div className="statement-filters">
            <label className="statement-filter">
              <span className="field-label">Member</span>
              <select
                className="input"
                value={memberFilter}
                onChange={(event) => setMemberFilter(event.target.value)}
                aria-label="Filter statement by family member"
              >
                <option value={ALL_MEMBERS}>All members (whole business)</option>
                {statementOwners.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
                {hasUnassigned && <option value={UNASSIGNED_MEMBER}>Unassigned</option>}
              </select>
            </label>
            <label className="statement-filter">
              <span className="field-label">Entry type</span>
              <select
                className="input"
                value={typeFilter}
                onChange={(event) =>
                  setTypeFilter(event.target.value as 'all' | BusinessTransactionKind)
                }
                aria-label="Filter statement by entry type"
              >
                <option value="all">All types</option>
                <option value="investment">Investment</option>
                <option value="profit">Profit earned</option>
                <option value="capital_withdrawal">Capital withdrawal</option>
              </select>
            </label>
            <label className="statement-filter">
              <span className="field-label">Month</span>
              <select
                className="input"
                value={monthFilter}
                onChange={(event) => setMonthFilter(event.target.value)}
                aria-label="Filter statement by month"
              >
                <option value="all">All months</option>
                {monthOptions.map((month) => (
                  <option key={month} value={month}>
                    {businessMonthLabel(month)}
                  </option>
                ))}
              </select>
            </label>
            {filtersActive && (
              <button type="button" className="lnk-btn statement-clear" onClick={resetFilters}>
                Clear filters
              </button>
            )}
          </div>

          {memberFilter !== ALL_MEMBERS && memberRow && (
            <p className="hint business-member-summary">
              <strong>{memberRow.owner ?? 'Unassigned'}</strong> — capital balance{' '}
              {formatInr(memberRow.capital_balance_paise)} · profit earned{' '}
              {formatInr(memberRow.profit_paise)} · XIRR {memberRow.xirr_pct ?? '—'} · simple
              return {memberRow.simple_return_pct ?? '—'}
            </p>
          )}

          {summary.transactions.length === 0 ? (
            <EmptyState title="No business entries yet">
              Start with an investment when capital goes in. Later add profit earned (how much was
              reinvested versus taken out) and any capital withdrawals.
            </EmptyState>
          ) : statementRows.length === 0 ? (
            <p className="state-note">
              No entries match these filters.{' '}
              <button type="button" className="lnk-btn" onClick={resetFilters}>
                Clear filters
              </button>
            </p>
          ) : (
            <div
              className="table-scroll"
              role="region"
              aria-label="Capital account statement"
              tabIndex={0}
            >
              <table
                className="ledger-table statement-table"
                aria-label="Capital account statement"
              >
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Entry</th>
                    <th>Member</th>
                    <th className="num">Investment</th>
                    <th className="num" title="Profit reinvested in the business">
                      Reinvested
                    </th>
                    <th className="num" title="Profit taken out by the member">
                      Taken out
                    </th>
                    <th className="num" title="Capital withdrawn by the member">
                      Withdrawn
                    </th>
                    <th className="num">Balance after</th>
                    {active && (
                      <th>
                        <span className="sr-only">Actions</span>
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {statementRows.map(({ item, balanceAfter }) => (
                    <tr key={item.id}>
                      <td className="fig">{formatDate(item.on)}</td>
                      <td className="statement-entry">
                        <div>{businessKindLabel(item.kind)}</div>
                        {item.kind === 'profit' && (
                          <div className="muted statement-note">
                            total profit {formatInr(item.amount_paise)}
                          </div>
                        )}
                        {item.note && <div className="muted statement-note">{item.note}</div>}
                      </td>
                      <td>{item.owner ?? 'Unassigned'}</td>
                      <td className="fig num">
                        {item.kind === 'investment' ? formatInr(item.amount_paise) : ''}
                      </td>
                      <td className="fig num">
                        {item.kind === 'profit' && item.reinvested_paise > 0
                          ? formatInr(item.reinvested_paise)
                          : ''}
                      </td>
                      <td className="fig num">
                        {item.kind === 'profit' && businessProfitTaken(item) > 0
                          ? formatInr(businessProfitTaken(item))
                          : ''}
                      </td>
                      <td className="fig num">
                        {item.kind === 'capital_withdrawal' ? formatInr(item.amount_paise) : ''}
                      </td>
                      <td className="fig num" style={{ fontWeight: 600 }}>
                        {formatInr(balanceAfter)}
                      </td>
                      {active && (
                        <td className="statement-actions">
                          <button
                            type="button"
                            className="lnk-btn"
                            onClick={() => startEdit(item)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="lnk-btn"
                            onClick={() => {
                              setNotice(null);
                              setEditError(null);
                              setEditingTxn(null);
                              setConfirmTxnId(item.id);
                              setFormNotice(null);
                            }}
                          >
                            Remove
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {statementRows.length > 0 && (
            <p className="hint statement-count">
              Showing {statementRows.length} of {scopedRows.length} entries
              {memberFilter === ALL_MEMBERS ? ' · whole business' : ' · selected member'}.
            </p>
          )}

          {summary.monthly.length > 0 && (
            <>
              <div className="statement-head">
                <h3 className="serif form-subhead">Monthly profit history</h3>
                <span className="muted statement-caption">
                  Whole business · return = month's profit ÷ opening capital
                </span>
              </div>
              <div
                className="table-scroll"
                role="region"
                aria-label="Monthly profit history"
                tabIndex={0}
              >
                <table
                  className="ledger-table statement-table"
                  aria-label="Monthly profit history"
                >
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th className="num">Opening capital</th>
                      <th className="num">Investment in</th>
                      <th className="num">Profit earned</th>
                      <th className="num">Reinvested</th>
                      <th className="num">Taken out</th>
                      <th className="num">Withdrawn</th>
                      <th className="num">Closing capital</th>
                      <th className="num">Return</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.monthly
                      .slice()
                      .reverse()
                      .map((row) => (
                        <tr key={row.month}>
                          <td>{businessMonthLabel(row.month)}</td>
                          <td className="fig num">{formatInr(row.opening_capital_paise)}</td>
                          <td className="fig num">
                            {row.invested_paise ? formatInr(row.invested_paise) : ''}
                          </td>
                          <td className="fig num credit">
                            {row.profit_paise ? formatInr(row.profit_paise) : ''}
                          </td>
                          <td className="fig num">
                            {row.reinvested_paise ? formatInr(row.reinvested_paise) : ''}
                          </td>
                          <td className="fig num">
                            {row.profit_taken_paise ? formatInr(row.profit_taken_paise) : ''}
                          </td>
                          <td className="fig num">
                            {row.withdrawn_paise ? formatInr(row.withdrawn_paise) : ''}
                          </td>
                          <td className="fig num" style={{ fontWeight: 600 }}>
                            {formatInr(row.closing_capital_paise)}
                          </td>
                          <td className="fig num">{row.return_pct ?? '—'}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {summary.by_owner.length > 0 && (
            <>
              <div className="statement-head">
                <h3 className="serif form-subhead">By family member</h3>
                <span className="muted statement-caption">
                  Each member's capital account · XIRR includes capital still in the business
                </span>
              </div>
              <div
                className="table-scroll"
                role="region"
                aria-label="Capital account by family member"
                tabIndex={0}
              >
                <table
                  className="ledger-table statement-table"
                  aria-label="Capital account by family member"
                >
                  <thead>
                    <tr>
                      <th>Member</th>
                      <th className="num">Capital balance</th>
                      <th className="num">Invested</th>
                      <th className="num">Profit earned</th>
                      <th className="num">Reinvested</th>
                      <th className="num">Taken out</th>
                      <th className="num">Withdrawn</th>
                      <th className="num">XIRR</th>
                      <th className="num">Simple return</th>
                      <th>
                        <span className="sr-only">Statement</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.by_owner.map((entry) => {
                      const rowKey = entry.owner ?? UNASSIGNED_MEMBER;
                      const selected = memberFilter === rowKey;
                      return (
                        <tr key={rowKey}>
                          <td>{entry.owner ?? 'Unassigned'}</td>
                          <td className="fig num" style={{ fontWeight: 600 }}>
                            {formatInr(entry.capital_balance_paise)}
                          </td>
                          <td className="fig num">{formatInr(entry.invested_paise)}</td>
                          <td className="fig num credit">{formatInr(entry.profit_paise)}</td>
                          <td className="fig num">
                            {entry.reinvested_paise ? formatInr(entry.reinvested_paise) : ''}
                          </td>
                          <td className="fig num">
                            {entry.profit_taken_paise ? formatInr(entry.profit_taken_paise) : ''}
                          </td>
                          <td className="fig num">
                            {entry.withdrawn_paise ? formatInr(entry.withdrawn_paise) : ''}
                          </td>
                          <td className="fig num">{entry.xirr_pct ?? '—'}</td>
                          <td className="fig num">{entry.simple_return_pct ?? '—'}</td>
                          <td className="statement-actions">
                            {selected ? (
                              <span className="muted">Showing</span>
                            ) : (
                              <button
                                type="button"
                                className="lnk-btn"
                                onClick={() => showMemberStatement(entry.owner)}
                              >
                                View statement
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {active && confirmTxnId !== null && (
            <section className="panel">
              <h3 className="serif form-subhead">Remove this ledger entry?</h3>
              <p className="panel-intro">
                Its effect on capital, profit and returns will be reversed, and the running balance
                recalculated. This cannot be undone.
              </p>
              {editError && <ErrorNote message={editError} />}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    const item = summary.transactions.find((txn) => txn.id === confirmTxnId);
                    if (item) void removeTxn(item);
                  }}
                  disabled={rowBusy !== null}
                >
                  {rowBusy !== null ? 'Removing…' : 'Remove entry'}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => {
                    setConfirmTxnId(null);
                    setEditError(null);
                  }}
                  disabled={rowBusy !== null}
                >
                  Cancel
                </button>
              </div>
            </section>
          )}

          {active && editingTxn && (
            <section className="panel">
              <h3 className="serif form-subhead">Edit ledger entry</h3>
              <form className="form" onSubmit={saveEdit} noValidate>
                <div className="form-grid">
                  <Field label="Entry type" htmlFor="business-edit-kind">
                    <select
                      id="business-edit-kind"
                      className="input"
                      value={editKind}
                      onChange={(event) => {
                        const next = event.target.value as BusinessTransactionKind;
                        setEditKind(next);
                        if (next !== 'profit') setEditReinvested('');
                      }}
                    >
                      <option value="investment">Investment (capital in)</option>
                      <option value="profit">Profit earned</option>
                      <option value="capital_withdrawal">Capital withdrawal (capital out)</option>
                    </select>
                  </Field>
                  <Field
                    label="Family member"
                    htmlFor="business-edit-owner"
                    hint="Who this entry belongs to."
                  >
                    <select
                      id="business-edit-owner"
                      className="input"
                      value={editOwner}
                      onChange={(event) => setEditOwner(event.target.value)}
                    >
                      <option value="">Unassigned</option>
                      {editOwnerOptions.map((option) => (
                        <option key={option.id} value={option.name}>
                          {option.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field
                    label={
                      editKind === 'profit'
                        ? 'Total profit (₹)'
                        : editKind === 'capital_withdrawal'
                          ? 'Amount withdrawn (₹)'
                          : 'Investment amount (₹)'
                    }
                    htmlFor="business-edit-amount"
                  >
                    <input
                      id="business-edit-amount"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={editAmount}
                      onChange={(event) => setEditAmount(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                  {editKind === 'profit' && (
                    <Field
                      label="Reinvested profit (₹)"
                      htmlFor="business-edit-reinvested"
                      hint="Left in the business. Leave blank if all of it was taken out."
                    >
                      <input
                        id="business-edit-reinvested"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={editReinvested}
                        onChange={(event) => setEditReinvested(event.target.value)}
                        placeholder="0"
                        autoComplete="off"
                      />
                    </Field>
                  )}
                  <Field label="Date" htmlFor="business-edit-date">
                    <input
                      id="business-edit-date"
                      className="input"
                      type="date"
                      value={editDate}
                      onChange={(event) => setEditDate(event.target.value)}
                    />
                  </Field>
                  <Field label="Note" htmlFor="business-edit-note" hint="Optional.">
                    <input
                      id="business-edit-note"
                      className="input"
                      type="text"
                      value={editNote}
                      onChange={(event) => setEditNote(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                </div>
                {editKind === 'profit' && (
                  <p className="hint form-hint">
                    <strong>
                      Taken out: {editTakenPaise !== null ? formatInr(editTakenPaise) : '—'}
                    </strong>
                    {editTakenPaise !== null &&
                    editAmountPaise !== null &&
                    editReinvestedPaise !== null
                      ? ` (${formatInr(editAmountPaise)} total profit − ${formatInr(editReinvestedPaise)} reinvested)`
                      : ' — enter the total profit and reinvested amount.'}
                  </p>
                )}
                {editError && <ErrorNote message={editError} />}
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={editBusy}>
                    {editBusy ? 'Saving…' : 'Save entry'}
                  </button>
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => {
                      setEditingTxn(null);
                      setEditError(null);
                    }}
                    disabled={editBusy}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {active && (
            <section className="panel">
              <h3 className="serif form-subhead">Add a ledger entry</h3>
              <form className="form" onSubmit={handleSubmit} noValidate>
                <div className="form-grid">
                  <Field label="Entry type" htmlFor="business-kind">
                    <select
                      id="business-kind"
                      className="input"
                      value={kind}
                      onChange={(event) =>
                        changeKind(event.target.value as BusinessTransactionKind)
                      }
                    >
                      <option value="investment">Investment (capital in)</option>
                      <option value="profit">Profit earned</option>
                      <option value="capital_withdrawal">Capital withdrawal (capital out)</option>
                    </select>
                  </Field>
                  <Field
                    label="Family member"
                    htmlFor="business-owner"
                    hint={
                      kind === 'profit'
                        ? 'Who earned this profit.'
                        : kind === 'capital_withdrawal'
                          ? 'Whose capital is being withdrawn.'
                          : 'Who put this capital in.'
                    }
                  >
                    <select
                      id="business-owner"
                      className="input"
                      value={member}
                      onChange={(event) => setMember(event.target.value)}
                    >
                      <option value="">Unassigned</option>
                      {activeOwnerOptions.map((option) => (
                        <option key={option.id} value={option.name}>
                          {option.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field
                    label={
                      kind === 'profit'
                        ? 'Total profit (₹)'
                        : kind === 'capital_withdrawal'
                          ? 'Amount withdrawn (₹)'
                          : 'Investment amount (₹)'
                    }
                    htmlFor="business-amount"
                  >
                    <input
                      id="business-amount"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={amount}
                      onChange={(event) => setAmount(event.target.value)}
                      placeholder={kind === 'investment' ? 'e.g. 1000000' : 'e.g. 200000'}
                      autoComplete="off"
                    />
                  </Field>
                  {kind === 'profit' && (
                    <Field
                      label="Reinvested profit (₹)"
                      htmlFor="business-reinvested"
                      hint="Left in the business. Leave blank if all of it was taken out."
                    >
                      <input
                        id="business-reinvested"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={reinvested}
                        onChange={(event) => setReinvested(event.target.value)}
                        placeholder="0"
                        autoComplete="off"
                      />
                    </Field>
                  )}
                  <Field
                    label="Date"
                    htmlFor="business-date"
                    hint="Optional. Defaults to today; cannot be in the future."
                  >
                    <input
                      id="business-date"
                      className="input"
                      type="date"
                      value={onDate}
                      onChange={(event) => setOnDate(event.target.value)}
                    />
                  </Field>
                  <Field label="Note" htmlFor="business-note" hint="Optional.">
                    <input
                      id="business-note"
                      className="input"
                      type="text"
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      placeholder={
                        kind === 'profit'
                          ? 'e.g. Quarterly profit, Q2'
                          : kind === 'capital_withdrawal'
                            ? 'e.g. Pulled out part of capital'
                            : 'e.g. Second capital infusion'
                      }
                      autoComplete="off"
                    />
                  </Field>
                </div>
                {kind === 'profit' && (
                  <p className="hint form-hint">
                    <strong>
                      Taken out: {addTakenPaise !== null ? formatInr(addTakenPaise) : '—'}
                    </strong>
                    {addTakenPaise !== null &&
                    addAmountPaise !== null &&
                    addReinvestedPaise !== null
                      ? ` (${formatInr(addAmountPaise)} total profit − ${formatInr(addReinvestedPaise)} reinvested)`
                      : ' — enter the total profit and reinvested amount.'}
                  </p>
                )}
                {formError && <ErrorNote message={formError} />}
                {formNotice && <Notice>{formNotice}</Notice>}
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={busy}>
                    {busy
                      ? 'Recording…'
                      : kind === 'investment'
                        ? 'Add investment'
                        : kind === 'profit'
                          ? 'Record profit'
                          : 'Withdraw capital'}
                  </button>
                </div>
              </form>
            </section>
          )}
        </>
      )}
    </section>
  );
}

function investmentKindLabel(kind: InvestmentTransactionKind): string {
  if (kind === 'investment') return 'Investment';
  if (kind === 'redemption') return 'Redemption';
  return 'Value update';
}

function investmentAmountFieldLabel(kind: InvestmentTransactionKind): string {
  if (kind === 'investment') return 'Investment amount (₹)';
  if (kind === 'redemption') return 'Redemption amount (₹)';
  return 'New current value (₹)';
}

function investmentAmountHint(kind: InvestmentTransactionKind): string {
  if (kind === 'investment') return 'New money put into the account.';
  if (kind === 'redemption') return 'Cash taken out of the account.';
  return 'Total account value as of this date. The statement shows the gain or loss vs the previous value.';
}

function parseInvestmentEntry(
  kind: InvestmentTransactionKind,
  amountInput: string,
): { amountPaise: number } | { error: string } {
  const amountPaise = rupeesToPaise(amountInput);
  if (kind === 'value_update') {
    if (amountPaise === null || amountPaise < 0) {
      return { error: 'Enter the new current value in rupees, for example 125000.' };
    }
    return { amountPaise };
  }
  if (amountPaise === null || amountPaise <= 0) {
    return {
      error:
        kind === 'redemption'
          ? 'Enter the redemption amount in rupees, for example 25000.'
          : 'Enter the investment amount in rupees, for example 10000.',
    };
  }
  return { amountPaise };
}

const MONTHLY_INVESTMENT_NOTE = 'Monthly investment';

type InvestmentPanelView = 'statement' | 'units-nav' | 'members' | 'monthly';

void BusinessPanel;

function InvestmentPanel({
  asset,
  active,
  onAssetChanged,
  view,
}: {
  asset: Asset;
  active: boolean;
  onAssetChanged: () => void;
  view: InvestmentPanelView;
}) {
  const {
    data: summary,
    loading,
    error,
    reload,
  } = useApi<InvestmentSummary>(() => api.getInvestmentSummary(asset.id), [asset.id]);
  const {
    data: memberLedgers,
    loading: memberLoading,
    error: memberError,
    reload: reloadMemberLedgers,
  } = useApi<InvestmentMemberLedgers>(
    () => api.getInvestmentMemberLedgers(asset.id),
    [asset.id, asset.owner_allocations],
  );
  const [selectedMember, setSelectedMember] = useState<string | null>(null);
  const [kind, setKind] = useState<InvestmentTransactionKind>('investment');
  const [amount, setAmount] = useState('');
  const [onDate, setOnDate] = useState(todayISO());
  const [note, setNote] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [formNotice, setFormNotice] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editingTxn, setEditingTxn] = useState<InvestmentTransaction | null>(null);
  const [editKind, setEditKind] = useState<InvestmentTransactionKind>('investment');
  const [editAmount, setEditAmount] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editNote, setEditNote] = useState('');
  const [editError, setEditError] = useState<string | null>(null);
  const [editBusy, setEditBusy] = useState(false);
  const [confirmTxnId, setConfirmTxnId] = useState<number | null>(null);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [typeFilter, setTypeFilter] = useState<'all' | InvestmentTransactionKind>('all');
  const [monthFilter, setMonthFilter] = useState('all');
  const [editingMonthly, setEditingMonthly] = useState(false);
  const [monthlyInput, setMonthlyInput] = useState(() =>
    asset.monthly_investment_paise > 0 ? paiseToRupeesInput(asset.monthly_investment_paise) : '',
  );
  const [monthlyError, setMonthlyError] = useState<string | null>(null);
  const [monthlyPlanNotice, setMonthlyPlanNotice] = useState<string | null>(null);
  const [monthlyBusy, setMonthlyBusy] = useState(false);
  const [confirmMonthly, setConfirmMonthly] = useState(false);
  const [editingUnitsNav, setEditingUnitsNav] = useState(false);
  const [unitsNavUnits, setUnitsNavUnits] = useState(() => unitsToInput(asset.units));
  const [unitsNavInput, setUnitsNavInput] = useState(() =>
    navPaiseToRupeesInput(asset.nav_paise),
  );
  const [unitsNavDate, setUnitsNavDate] = useState(todayISO());
  const [unitsNavNote, setUnitsNavNote] = useState('');
  const [unitsNavError, setUnitsNavError] = useState<string | null>(null);
  const [unitsNavNotice, setUnitsNavNotice] = useState<string | null>(null);
  const [unitsNavBusy, setUnitsNavBusy] = useState(false);

  const today = todayISO();
  const memberList = memberLedgers?.members ?? [];
  const activeMember = resolveMemberLedger(memberList, selectedMember);
  const activeMemberIndex = activeMember
    ? memberList.findIndex((member) => member.owner === activeMember.owner)
    : -1;
  const memberOwnershipNotice = memberLedgers
    ? ownershipNotice(memberLedgers.ownership_state, memberLedgers.reconciliation)
    : null;
  const memberXirrCaption = activeMember
    ? xirrCoverageCaption(activeMember.xirr_covered, activeMember.xirr_cash_flow_count)
    : '';
  const monthlyPlan = summary?.monthly_plan;
  const monthKey = monthlyPlan?.month ?? today.slice(0, 7);
  const monthLabel = formatMonth(monthKey);
  const monthlyAmount = asset.monthly_investment_paise ?? 0;
  const fallbackMonthlyDone = (summary?.transactions ?? []).find(
    (item) =>
      item.kind === 'investment' &&
      item.note === MONTHLY_INVESTMENT_NOTE &&
      item.on.slice(0, 7) === monthKey,
  );
  const monthlyDone =
    monthlyPlan?.status === 'recorded'
      ? {
          amount_paise: monthlyPlan.recorded_paise ?? monthlyAmount,
          on: monthlyPlan.recorded_on ?? '',
        }
      : monthlyPlan
        ? undefined
        : fallbackMonthlyDone;
  const monthlyPlanStatus =
    monthlyPlan?.status ??
    (monthlyAmount <= 0
      ? 'unset'
      : monthlyDone
        ? 'recorded'
        : active
          ? 'pending'
          : 'inactive');
  const monthlyPlanSource = monthlyPlan?.source ?? (monthlyDone ? 'manual' : null);
  const isUnitsNavCategory = asset.category === 'stocks' || asset.category === 'mutual_funds';
  const unitsNavParsed = parseUnitsNavInputs(unitsNavUnits, unitsNavInput);
  const unitsNavSnapshots = (summary?.transactions ?? [])
    .filter(
      (item) =>
        item.kind === 'value_update' &&
        item.units !== null &&
        item.units !== undefined &&
        item.nav_paise !== null &&
        item.nav_paise !== undefined,
    )
    .slice()
    .reverse();
  const summaryUnits = summary?.units ?? asset.units ?? null;
  const summaryNavPaise = summary?.nav_paise ?? asset.nav_paise ?? null;
  const latestUnitsSnapshot = unitsNavSnapshots[0] ?? null;
  const latestSnapshotValuePaise =
    latestUnitsSnapshot?.amount_paise ?? summary?.current_value_paise ?? 0;
  const snapshotDiffersFromLedger = Boolean(
    latestUnitsSnapshot &&
      summary &&
      latestUnitsSnapshot.amount_paise !== summary.current_value_paise,
  );

  useEffect(() => {
    if (monthlyPlanStatus !== 'pending' || !active || monthlyAmount <= 0) {
      setConfirmMonthly(false);
    }
  }, [monthlyPlanStatus, active, monthlyAmount]);

  useEffect(() => {
    setSelectedMember(null);
  }, [asset.id]);

  useEffect(() => {
    if (summaryUnits && kind === 'value_update') {
      setKind('investment');
      setFormError(null);
    }
  }, [summaryUnits, kind]);

  useEffect(() => {
    if (!memberLedgers) return;
    const nextSelected = pruneSelectedMember(memberLedgers.members, selectedMember);
    if (nextSelected !== selectedMember) setSelectedMember(nextSelected);
  }, [memberLedgers, selectedMember]);

  function selectMemberTab(index: number, focus = false) {
    const member = memberList[index];
    if (!member) return;
    setSelectedMember(member.owner);
    if (focus) {
      window.requestAnimationFrame(() => {
        document.getElementById(`investment-member-tab-${index}`)?.focus();
      });
    }
  }

  function handleMemberTabKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>, index: number) {
    const nextIndex = nextMemberTabIndex(event.key, index, memberList.length);
    if (nextIndex === null) return;
    event.preventDefault();
    selectMemberTab(nextIndex, true);
  }

  const monthOptions = Array.from(
    new Set((summary?.transactions ?? []).map((item) => item.on.slice(0, 7))),
  )
    .sort()
    .reverse();
  const filtersActive = typeFilter !== 'all' || monthFilter !== 'all';
  const statementRows = (summary?.transactions ?? [])
    .filter(
      (item) =>
        (typeFilter === 'all' || item.kind === typeFilter) &&
        (monthFilter === 'all' || item.on.slice(0, 7) === monthFilter),
    )
    .slice()
    .reverse();

  function resetFilters() {
    setTypeFilter('all');
    setMonthFilter('all');
  }

  function changeKind(next: InvestmentTransactionKind) {
    setKind(next);
    setFormError(null);
    setFormNotice(null);
  }

  function startEdit(item: InvestmentTransaction) {
    setNotice(null);
    setConfirmTxnId(null);
    setEditError(null);
    setEditingTxn(item);
    setEditKind(item.kind);
    setEditAmount(paiseToRupeesInput(item.amount_paise));
    setEditDate(item.on);
    setEditNote(item.note ?? '');
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingTxn || editBusy) return;
    const parsed = parseInvestmentEntry(editKind, editAmount);
    if ('error' in parsed) {
      setEditError(parsed.error);
      return;
    }
    setEditBusy(true);
    setEditError(null);
    setNotice(null);
    try {
      await api.updateInvestmentTransaction(asset.id, editingTxn.id, {
        kind: editKind,
        amount_paise: parsed.amountPaise,
        ...(editDate ? { on: editDate } : {}),
        note: editNote.trim(),
      });
      setNotice('Ledger entry updated.');
      setEditingTxn(null);
      reload();
      reloadMemberLedgers();
      onAssetChanged();
    } catch (err) {
      setEditError(errorMessage(err));
    } finally {
      setEditBusy(false);
    }
  }

  async function removeTxn(item: InvestmentTransaction) {
    if (rowBusy !== null) return;
    setRowBusy(item.id);
    setNotice(null);
    setEditError(null);
    try {
      await api.removeInvestmentTransaction(asset.id, item.id);
      setConfirmTxnId(null);
      if (editingTxn?.id === item.id) setEditingTxn(null);
      setNotice('Ledger entry removed. Invested cost, value and returns were recalculated.');
      reload();
      reloadMemberLedgers();
      onAssetChanged();
    } catch (err) {
      setEditError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setFormNotice(null);
    setNotice(null);
    const parsed = parseInvestmentEntry(kind, amount);
    if ('error' in parsed) {
      setFormError(parsed.error);
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      await api.addInvestmentTransaction(asset.id, {
        kind,
        amount_paise: parsed.amountPaise,
        ...(onDate ? { on: onDate } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const message =
        kind === 'investment'
          ? `Investment of ${formatInr(parsed.amountPaise)} recorded in ${asset.name}.`
          : kind === 'redemption'
            ? `Redemption of ${formatInr(parsed.amountPaise)} recorded from ${asset.name}.`
            : `${asset.name} value updated to ${formatInr(parsed.amountPaise)}.`;
      setAmount('');
      setNote('');
      setFormNotice(message);
      reload();
      reloadMemberLedgers();
      onAssetChanged();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveMonthlyAmount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (monthlyBusy) return;
    setMonthlyError(null);
    setMonthlyPlanNotice(null);
    const parsed = monthlyInput.trim() === '' ? 0 : rupeesToPaise(monthlyInput);
    if (parsed === null || parsed < 0) {
      setMonthlyError('Enter the monthly amount in rupees, or leave it blank to clear it.');
      return;
    }
    setMonthlyBusy(true);
    try {
      await api.updateAsset(asset.id, { monthly_investment_paise: parsed });
      setEditingMonthly(false);
      setMonthlyPlanNotice(
        parsed > 0
          ? `Monthly investment set to ${formatInr(parsed)}.`
          : 'Monthly investment cleared.',
      );
      reload();
      onAssetChanged();
    } catch (err) {
      setMonthlyError(errorMessage(err));
    } finally {
      setMonthlyBusy(false);
    }
  }

  async function investMonthly() {
    if (monthlyBusy || monthlyAmount <= 0) return;
    setMonthlyBusy(true);
    setMonthlyError(null);
    setMonthlyPlanNotice(null);
    try {
      await api.addInvestmentTransaction(asset.id, {
        kind: 'investment',
        amount_paise: monthlyAmount,
        on: today,
        note: MONTHLY_INVESTMENT_NOTE,
      });
      setConfirmMonthly(false);
      reload();
      reloadMemberLedgers();
      onAssetChanged();
    } catch (err) {
      setMonthlyError(errorMessage(err));
    } finally {
      setMonthlyBusy(false);
    }
  }

  function startUnitsNavEdit() {
    setUnitsNavUnits(unitsToInput(asset.units));
    setUnitsNavInput(navPaiseToRupeesInput(asset.nav_paise));
    setUnitsNavDate(today);
    setUnitsNavNote('');
    setUnitsNavError(null);
    setUnitsNavNotice(null);
    setEditingUnitsNav(true);
    window.requestAnimationFrame(() => {
      document.getElementById('units-nav-units')?.focus();
    });
  }

  function cancelUnitsNavEdit() {
    setEditingUnitsNav(false);
    setUnitsNavError(null);
    setUnitsNavNotice(null);
  }

  async function saveUnitsNav(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (unitsNavBusy) return;
    setUnitsNavNotice(null);
    const parsed = parseUnitsNavInputs(unitsNavUnits, unitsNavInput);
    if (parsed.status === 'empty') {
      setUnitsNavError('Enter units and NAV per unit.');
      return;
    }
    if (parsed.status === 'error') {
      setUnitsNavError(parsed.error);
      return;
    }
    setUnitsNavBusy(true);
    setUnitsNavError(null);
    try {
      await api.updateUnitsNav(asset.id, {
        units: parsed.preview.units,
        nav_paise: parsed.preview.navPaise,
        ...(unitsNavDate ? { on: unitsNavDate } : {}),
        ...(unitsNavNote.trim() ? { note: unitsNavNote.trim() } : {}),
      });
      setUnitsNavNotice(
        `Valuation recorded: ${parsed.preview.units} units × ${formatNavPaiseRupees(parsed.preview.navPaise)} = ${formatInrBig(parsed.preview.valuePaise)}.`,
      );
      setEditingUnitsNav(false);
      setUnitsNavNote('');
      reload();
      reloadMemberLedgers();
      onAssetChanged();
    } catch (err) {
      setUnitsNavError(errorMessage(err));
    } finally {
      setUnitsNavBusy(false);
    }
  }

  const panelTitle =
    view === 'units-nav'
      ? 'Units & NAV'
      : view === 'members'
        ? 'By family member'
        : view === 'monthly'
          ? 'Monthly investment'
          : 'Investment statement';
  const panelIntro =
    view === 'units-nav'
      ? 'Track this holding by quantity and NAV per unit. Current value is units × NAV rounded half-up to paise; each update adds a valuation entry without changing cost basis or XIRR.'
      : view === 'members'
        ? 'Each family member’s sub-ledger applies the current ownership split to every historical entry. Edit ownership from Edit asset.'
        : view === 'monthly'
          ? 'Set or change the fixed monthly investment recorded automatically for this account.'
          : `Record contributions, redemptions and value updates for ${asset.name}. Statement rows show the invested cost and account value after each entry.`;

  return (
    <section className="section investment-panel">
      <h2 className="serif" tabIndex={-1}>
        {panelTitle}
      </h2>
      <p className="section-intro muted">{panelIntro}</p>

      {loading && !summary && <Loading label="Loading investment activity…" />}
      {error && <ErrorBlock message={error} onRetry={reload} />}

      {summary && (
        <>
          <div className="stat-strip">
            <div className="stat">
              <div className="stat-fig serif fig">{formatInr(summary.current_value_paise)}</div>
              <p className="stat-caption muted">account value</p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{formatInr(summary.invested_paise)}</div>
              <p className="stat-caption muted">
                invested cost · {formatInr(summary.total_contributions_paise)} contributed
              </p>
            </div>
            <div className="stat">
              <div
                className={`stat-fig serif fig${
                  summary.gain_paise > 0 ? ' credit' : summary.gain_paise < 0 ? ' debit' : ''
                }`}
              >
                {formatInr(summary.gain_paise)}
              </div>
              <p className="stat-caption muted">
                total gain · simple return {summary.simple_return_pct ?? '—'}
              </p>
            </div>
            <div className="stat">
              <div className="stat-fig serif fig">{summary.xirr_pct ?? '—'}</div>
              <p className="stat-caption muted">XIRR — annualised, money-weighted</p>
            </div>
          </div>
          <p className="hint business-tally">
            Contributed {formatInr(summary.total_contributions_paise)} · redeemed{' '}
            {formatInr(summary.total_redemptions_paise)} · realised gain{' '}
            {formatInr(summary.total_realised_gain_paise)} · remaining cost{' '}
            {formatInr(summary.invested_paise)}
          </p>
          {notice && <Notice>{notice}</Notice>}

          {view === 'units-nav' && isUnitsNavCategory && (
            <section
              id="investment-units-nav"
              className="panel units-nav-panel"
              aria-labelledby="units-nav-title"
            >
              <div className="units-nav-head">
                <div>
                  <h3 id="units-nav-title" className="serif form-subhead">
                    Current holding
                  </h3>
                  <p className="hint">
                    Track this holding by quantity and NAV per unit. Current value is units ×
                    NAV rounded half-up to paise; each update appends a value update to the
                    statement without changing cost basis or XIRR.
                  </p>
                </div>
                <span className="tag">
                  {summaryUnits && summaryNavPaise ? 'Tracked by units' : 'Rupee ledger'}
                </span>
              </div>

              {summaryUnits && summaryNavPaise ? (
                <dl className="kv">
                  <div className="kv-row">
                    <dt className="muted">Units</dt>
                    <dd className="fig num">{summaryUnits}</dd>
                  </div>
                  <div className="kv-row">
                    <dt className="muted">NAV per unit</dt>
                    <dd className="fig num">{formatNavPaiseRupees(summaryNavPaise)}</dd>
                  </div>
                  <div className="kv-row">
                    <dt className="muted">Latest snapshot value</dt>
                    <dd className="fig num">
                      {latestUnitsSnapshot
                        ? `${latestUnitsSnapshot.units} units × ${formatNavPaiseRupees(latestUnitsSnapshot.nav_paise)} = ${formatInr(latestSnapshotValuePaise)}`
                        : formatInr(summary.current_value_paise)}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="state-note">
                  This stocks/mutual-fund account currently uses rupee-only ledger values. Set
                  units and NAV per unit to value it as units × NAV; existing contributions,
                  redemptions and XIRR remain unchanged.
                </p>
              )}

              {summaryUnits && summaryNavPaise && snapshotDiffersFromLedger && (
                <p className="state-note">
                  Current ledger value is {formatInr(summary.current_value_paise)}; contributions,
                  redemptions or other entries changed it after the {formatDate(latestUnitsSnapshot?.on)} units × NAV
                  snapshot. Record a new units &amp; NAV update to set the value from units × NAV
                  again.
                </p>
              )}

              {unitsNavNotice && <Notice>{unitsNavNotice}</Notice>}

              {!editingUnitsNav && active && (
                <div className="form-actions">
                  <button type="button" className="btn-quiet" onClick={startUnitsNavEdit}>
                    {summaryUnits && summaryNavPaise ? 'Update units & NAV' : 'Set units & NAV'}
                  </button>
                </div>
              )}
              {!active && (
                <p className="hint">Restore this asset to update units and NAV.</p>
              )}

              {editingUnitsNav && active && (
                <form className="form" onSubmit={saveUnitsNav} noValidate>
                  <div className="form-grid">
                    <Field
                      label="Units"
                      htmlFor="units-nav-units"
                      hint="Positive quantity with up to 6 decimals."
                    >
                      <input
                        id="units-nav-units"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={unitsNavUnits}
                        onChange={(event) => setUnitsNavUnits(event.target.value)}
                        placeholder="e.g. 10.5"
                        autoComplete="off"
                      />
                    </Field>
                    <Field
                      label="NAV per unit (₹)"
                      htmlFor="units-nav-price"
                      hint="Price per unit in rupees with up to 6 decimals."
                    >
                      <input
                        id="units-nav-price"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={unitsNavInput}
                        onChange={(event) => setUnitsNavInput(event.target.value)}
                        placeholder="e.g. 123.4567"
                        autoComplete="off"
                      />
                    </Field>
                    <Field
                      label="Valuation date"
                      htmlFor="units-nav-date"
                      hint="Defaults to today; cannot be in the future or before the latest value update."
                    >
                      <input
                        id="units-nav-date"
                        className="input"
                        type="date"
                        value={unitsNavDate}
                        onChange={(event) => setUnitsNavDate(event.target.value)}
                      />
                    </Field>
                    <Field label="Note" htmlFor="units-nav-note" hint="Optional.">
                      <input
                        id="units-nav-note"
                        className="input"
                        type="text"
                        value={unitsNavNote}
                        onChange={(event) => setUnitsNavNote(event.target.value)}
                        placeholder="e.g. Monthly statement NAV"
                        autoComplete="off"
                      />
                    </Field>
                  </div>
                  {unitsNavParsed.status === 'ok' && (
                    <p
                      className="hint form-hint"
                      id="units-nav-preview"
                      aria-live="polite"
                    >
                      <strong>
                        Value: {formatInrBig(unitsNavParsed.preview.valuePaise)}
                      </strong>{' '}
                      ({unitsNavParsed.preview.units} units ×{' '}
                      {formatNavPaiseRupees(unitsNavParsed.preview.navPaise)}/unit, rounded
                      half-up to paise)
                    </p>
                  )}
                  {unitsNavParsed.status === 'error' && (
                    <p className="hint form-hint" aria-live="polite">
                      Units and NAV: {unitsNavParsed.error}
                    </p>
                  )}
                  {unitsNavError && <ErrorNote message={unitsNavError} />}
                  <div className="form-actions">
                    <button type="submit" className="btn" disabled={unitsNavBusy}>
                      {unitsNavBusy ? 'Saving…' : 'Save units & NAV'}
                    </button>
                    <button
                      type="button"
                      className="btn-quiet"
                      onClick={cancelUnitsNavEdit}
                      disabled={unitsNavBusy}
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}

              {unitsNavSnapshots.length > 0 && (
                <div className="units-nav-history">
                  <div className="statement-head">
                    <h4 className="serif form-subhead">Valuation history</h4>
                    <span className="muted statement-caption">
                      Newest first · units × NAV snapshots from the statement
                    </span>
                  </div>
                  <div
                    className="table-scroll"
                    role="region"
                    aria-label="Units and NAV valuation history"
                    tabIndex={0}
                  >
                    <table
                      className="ledger-table statement-table"
                      aria-label="Units and NAV valuation history"
                    >
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th className="num">Units</th>
                          <th className="num">NAV per unit</th>
                          <th className="num">Value</th>
                          <th>Note</th>
                        </tr>
                      </thead>
                      <tbody>
                        {unitsNavSnapshots.map((item) => (
                          <tr key={item.id}>
                            <td className="fig">{formatDate(item.on)}</td>
                            <td className="fig num">{item.units}</td>
                            <td className="fig num">
                              {formatNavPaiseRupees(item.nav_paise)}
                            </td>
                            <td className="fig num" style={{ fontWeight: 600 }}>
                              {formatInr(item.amount_paise)}
                            </td>
                            <td>{item.note ?? '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </section>
          )}

          {view === 'members' && (
            <>
          <section
            id="investment-member-ledgers"
            className="panel member-ledgers"
            aria-labelledby="investment-member-ledgers-title"
          >
            <div className="member-ledgers-head">
              <div>
                <h3 id="investment-member-ledgers-title" className="serif form-subhead">
                  Member sub-ledgers
                </h3>
                <p className="hint">
                  Member sub-ledgers apply the current ownership split to every historical
                  entry; edit ownership from Edit asset.
                </p>
              </div>
              {memberLedgers && (
                <span className="tag">
                  {memberLedgers.ownership_state === 'allocated'
                    ? `${memberLedgers.member_count} member${memberLedgers.member_count === 1 ? '' : 's'}`
                    : memberLedgers.ownership_state === 'unassigned'
                      ? 'Unassigned'
                      : memberLedgers.ownership_state === 'partial'
                        ? 'Partial ownership'
                        : 'Over-allocated'}
                </span>
              )}
            </div>

            {memberLoading && !memberLedgers && (
              <Loading label="Loading member sub-ledgers…" />
            )}
            {memberError && (
              <ErrorBlock message={memberError} onRetry={reloadMemberLedgers} />
            )}

            {memberLedgers && memberList.length === 0 && (
              <div role="status">
                <p className="state-note member-ledgers-empty">
                  {memberLedgers.ownership_state === 'unassigned'
                    ? 'Unassigned — this account has no family-member shares, so there are no member sub-ledgers. The household ledger above still includes it; use Edit asset to allocate ownership shares.'
                    : memberLedgers.filtered_owner
                      ? `No member sub-ledger matches “${memberLedgers.filtered_owner}”.`
                      : 'No member sub-ledgers are available for this ownership split.'}
                </p>
              </div>
            )}

            {memberLedgers && memberList.length > 0 && (
              <>
                {memberOwnershipNotice && (
                  <p className="state-note member-ledgers-note">{memberOwnershipNotice}</p>
                )}
                <div
                  className="tabs member-ledgers-tabs"
                  role="tablist"
                  aria-label="Family member investment sub-ledgers"
                >
                  {memberList.map((member, index) => {
                    const selected = member.owner === activeMember?.owner;
                    return (
                      <button
                        key={member.owner}
                        id={`investment-member-tab-${index}`}
                        type="button"
                        role="tab"
                        className={`tab${selected ? ' current' : ''}`}
                        aria-selected={selected}
                        aria-controls="investment-member-panel"
                        tabIndex={selected ? 0 : -1}
                        onClick={() => selectMemberTab(index)}
                        onKeyDown={(event) => handleMemberTabKeyDown(event, index)}
                      >
                        <span>{member.owner}</span>
                        <span className="member-ledger-share">{member.share_pct}</span>
                        {!member.owner_active && (
                          <span className="tag member-ledger-inactive">Inactive</span>
                        )}
                      </button>
                    );
                  })}
                </div>

                {activeMember && activeMemberIndex >= 0 && (
                  <div
                    id="investment-member-panel"
                    className="member-ledger-panel"
                    role="tabpanel"
                    aria-labelledby={`investment-member-tab-${activeMemberIndex}`}
                    tabIndex={0}
                  >
                    <div className="member-ledger-heading">
                      <div>
                        <h4 className="member-ledger-name">{activeMember.owner}</h4>
                        <p className="hint member-ledger-meta">
                          {activeMember.share_pct} ownership share
                          {!activeMember.owner_active ? ' · inactive owner' : ''}
                        </p>
                      </div>
                    </div>

                    <div className="stat-strip member-ledger-stats">
                      <div className="stat">
                        <div className="stat-fig serif fig">
                          {formatInr(activeMember.current_value_paise)}
                        </div>
                        <p className="stat-caption muted">share value</p>
                      </div>
                      <div className="stat">
                        <div className="stat-fig serif fig">
                          {formatInr(activeMember.invested_paise)}
                        </div>
                        <p className="stat-caption muted">
                          invested cost · {formatInr(activeMember.total_contributions_paise)}{' '}
                          contributed
                        </p>
                      </div>
                      <div className="stat">
                        <div
                          className={`stat-fig serif fig${
                            activeMember.gain_paise > 0
                              ? ' credit'
                              : activeMember.gain_paise < 0
                                ? ' debit'
                                : ''
                          }`}
                        >
                          {formatInr(activeMember.gain_paise)}
                        </div>
                        <p className="stat-caption muted">
                          total gain · simple return {activeMember.simple_return_pct ?? '—'}
                        </p>
                      </div>
                      <div className="stat">
                        <div className="stat-fig serif fig">
                          {activeMember.xirr_pct ?? '—'}
                        </div>
                        <p className="stat-caption muted">XIRR — {memberXirrCaption}</p>
                      </div>
                    </div>

                    <p className="hint business-tally member-ledger-tally">
                      Contributed {formatInr(activeMember.total_contributions_paise)} · redeemed{' '}
                      {formatInr(activeMember.total_redemptions_paise)} · realised gain{' '}
                      {formatInr(activeMember.total_realised_gain_paise)} · remaining cost{' '}
                      {formatInr(activeMember.invested_paise)}
                    </p>

                    <div className="statement-head member-ledger-statement-head">
                      <h5 className="serif form-subhead member-ledger-statement-title">
                        Member statement
                      </h5>
                      <span className="muted statement-caption">
                        Read-only · newest first · scaled from the household ledger at the
                        member's current share
                      </span>
                    </div>

                    {activeMember.transactions.length === 0 ? (
                      <p className="state-note">No ledger entries recorded for this member yet.</p>
                    ) : (
                      <div
                        className="table-scroll"
                        role="region"
                        aria-label={`${activeMember.owner} investment sub-ledger statement`}
                        tabIndex={0}
                      >
                        <table
                          className="ledger-table statement-table member-ledger-table"
                          aria-label={`${activeMember.owner} investment sub-ledger statement`}
                        >
                          <thead>
                            <tr>
                              <th>Date</th>
                              <th>Entry</th>
                              <th className="num">Amount</th>
                              <th className="num">Invested</th>
                              <th className="num">Value after</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeMember.transactions
                              .slice()
                              .reverse()
                              .map((item) => {
                                const delta = item.amount_delta_paise;
                                const amountClass =
                                  item.kind === 'redemption' ||
                                  (item.kind === 'value_update' && delta < 0)
                                    ? 'debit'
                                    : item.kind === 'value_update' && delta > 0
                                      ? 'credit'
                                      : '';
                                const amountText =
                                  delta > 0
                                    ? `+${formatInr(delta)}`
                                    : delta < 0
                                      ? `−${formatInr(Math.abs(delta))}`
                                      : formatInr(0);
                                return (
                                  <tr key={item.id}>
                                    <td className="fig">{formatDate(item.on)}</td>
                                    <td className="statement-entry">
                                      <div>{investmentKindLabel(item.kind)}</div>
                                      {item.kind === 'value_update' && (
                                        <div className="muted statement-note">
                                          new value {formatInr(item.amount_paise)}
                                        </div>
                                      )}
                                      {item.kind === 'redemption' &&
                                        item.realised_gain_paise !== 0 && (
                                          <div className="muted statement-note">
                                            realised{' '}
                                            {item.realised_gain_paise > 0 ? 'gain' : 'loss'}{' '}
                                            {formatInr(Math.abs(item.realised_gain_paise))}
                                          </div>
                                        )}
                                      {item.note && (
                                        <div className="muted statement-note">{item.note}</div>
                                      )}
                                    </td>
                                    <td className={`fig num ${amountClass}`}>{amountText}</td>
                                    <td className="fig num">
                                      {formatInr(item.invested_after_paise)}
                                    </td>
                                    <td className="fig num" style={{ fontWeight: 600 }}>
                                      {formatInr(item.value_after_paise)}
                                    </td>
                                  </tr>
                                );
                              })}
                          </tbody>
                        </table>
                      </div>
                    )}

                    <p className="hint member-ledger-coverage">
                      {activeMember.transactions.length} household{' '}
                      {activeMember.transactions.length === 1 ? 'entry' : 'entries'} allocated
                      to {activeMember.owner} · {memberLedgers.xirr_member_count} of{' '}
                      {memberLedgers.member_count} member
                      {memberLedgers.member_count === 1 ? '' : 's'} with an XIRR solution.
                    </p>
                  </div>
                )}
              </>
            )}
          </section>
            </>
          )}

          {view === 'monthly' && (
            <>
          <section className="panel monthly-plan" aria-label="Monthly investment">
            <div className="monthly-plan-head">
              <div className="monthly-plan-title">
                <h3 className="serif form-subhead">Monthly plan details</h3>
                {summary && monthlyAmount > 0 && (
                  <span
                    className={`status-pill ${
                      monthlyPlanStatus === 'recorded' ? 'status-active' : 'status-muted'
                    }`}
                  >
                    {monthlyPlanStatus === 'recorded'
                      ? monthlyPlanSource === 'auto'
                        ? 'Auto-recorded'
                        : 'Recorded'
                      : monthlyPlanStatus === 'pending'
                        ? 'Pending'
                        : monthlyPlanStatus === 'skipped'
                          ? 'Skipped this month'
                          : monthlyPlanStatus === 'inactive'
                            ? 'Paused'
                            : 'Not set'}
                  </span>
                )}
              </div>
              {!editingMonthly && (
                <button
                  type="button"
                  className="lnk-btn"
                  onClick={() => {
                    setMonthlyInput(
                      asset.monthly_investment_paise > 0
                        ? paiseToRupeesInput(asset.monthly_investment_paise)
                        : '',
                    );
                    setMonthlyError(null);
                    setMonthlyPlanNotice(null);
                    setEditingMonthly(true);
                  }}
                >
                  {asset.monthly_investment_paise > 0 ? 'Change amount' : 'Set amount'}
                </button>
              )}
            </div>

            {editingMonthly ? (
              <form className="form" onSubmit={saveMonthlyAmount} noValidate>
                <Field
                  label="Fixed monthly amount (₹)"
                  htmlFor="investment-monthly-amount"
                  hint="Leave blank or 0 to clear the monthly plan. Active assets auto-record it monthly."
                >
                  <input
                    id="investment-monthly-amount"
                    className="input fig"
                    type="text"
                    inputMode="decimal"
                    value={monthlyInput}
                    onChange={(event) => setMonthlyInput(event.target.value)}
                    placeholder="e.g. 5000"
                    autoComplete="off"
                  />
                </Field>
                {monthlyError && <ErrorNote message={monthlyError} />}
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={monthlyBusy}>
                    {monthlyBusy ? 'Saving…' : 'Save monthly amount'}
                  </button>
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => {
                      setEditingMonthly(false);
                      setMonthlyError(null);
                    }}
                    disabled={monthlyBusy}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : asset.monthly_investment_paise > 0 ? (
              <div className="monthly-plan-row">
                <div>
                  <div className="monthly-plan-fig fig">
                    {formatInr(asset.monthly_investment_paise)}{' '}
                    <span className="muted small">per month</span>
                  </div>
                  <p className="hint">
                    {monthlyPlanStatus === 'recorded' && monthlyDone
                      ? `${monthlyPlanSource === 'auto' ? 'Auto-recorded' : 'Recorded'} for ${monthLabel}: ${formatInr(monthlyDone.amount_paise)} on ${formatDate(monthlyDone.on)}.`
                      : monthlyPlanStatus === 'pending'
                        ? `Scheduled to auto-invest for ${monthLabel} on the daily 09:00 IST check. You can record it now instead.`
                        : monthlyPlanStatus === 'skipped'
                          ? `Auto-investment already ran for ${monthLabel}, but the entry was edited or removed. It won't be auto-added again this month; use Add a ledger entry if you still want it.`
                          : monthlyPlanStatus === 'inactive'
                            ? `Monthly plan is paused while this asset is not active.`
                            : `One-click investment for ${monthLabel}.`}
                  </p>
                </div>
                {monthlyPlanStatus === 'pending' && active && (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setMonthlyError(null);
                      setMonthlyPlanNotice(null);
                      setConfirmMonthly(true);
                    }}
                  >
                    Invest {formatInr(asset.monthly_investment_paise)} for {monthLabel}
                  </button>
                )}
              </div>
            ) : (
              <p className="hint">
                Set a fixed monthly amount to auto-invest each month (daily 09:00 IST check), or
                use the one-click button for {monthLabel}.
              </p>
            )}

            {monthlyPlanNotice && !confirmMonthly && <Notice>{monthlyPlanNotice}</Notice>}
            {monthlyError && !editingMonthly && !confirmMonthly && (
              <ErrorNote message={monthlyError} />
            )}

            {confirmMonthly && monthlyPlanStatus === 'pending' && active && monthlyAmount > 0 && (
              <div className="confirm-box monthly-confirm" role="group" aria-label="Confirm monthly investment">
                <p>
                  Record {formatInr(monthlyAmount)} as an investment in {asset.name} dated today (
                  {formatDate(today)})?
                </p>
                {monthlyError && <ErrorNote message={monthlyError} />}
                <div className="form-actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => void investMonthly()}
                    disabled={monthlyBusy}
                  >
                    {monthlyBusy
                      ? 'Recording…'
                      : `Confirm ${formatInr(monthlyAmount)} investment`}
                  </button>
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => {
                      setConfirmMonthly(false);
                      setMonthlyError(null);
                    }}
                    disabled={monthlyBusy}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </section>
            </>
          )}

          {view === 'statement' && (
            <>
          <div id="investment-statement" className="statement-head">
            <h3 className="serif form-subhead">Statement</h3>
            <span className="muted statement-caption">
              Newest first · value and cost after each entry · value updates show the change from
              the previous value
            </span>
          </div>

          <div className="statement-filters">
            <label className="statement-filter">
              <span className="field-label">Entry type</span>
              <select
                className="input"
                value={typeFilter}
                onChange={(event) =>
                  setTypeFilter(event.target.value as 'all' | InvestmentTransactionKind)
                }
                aria-label="Filter investments by entry type"
              >
                <option value="all">All types</option>
                <option value="investment">Investment</option>
                <option value="redemption">Redemption</option>
                <option value="value_update">Value update</option>
              </select>
            </label>
            <label className="statement-filter">
              <span className="field-label">Month</span>
              <select
                className="input"
                value={monthFilter}
                onChange={(event) => setMonthFilter(event.target.value)}
                aria-label="Filter investments by month"
              >
                <option value="all">All months</option>
                {monthOptions.map((month) => (
                  <option key={month} value={month}>
                    {businessMonthLabel(month)}
                  </option>
                ))}
              </select>
            </label>
            {filtersActive && (
              <button type="button" className="lnk-btn statement-clear" onClick={resetFilters}>
                Clear filters
              </button>
            )}
          </div>

          {summary.transactions.length === 0 ? (
            <EmptyState title="No investment entries yet">
              Add the first monthly investment, or a value update if you are tracking an existing
              balance.
            </EmptyState>
          ) : statementRows.length === 0 ? (
            <p className="state-note">
              No entries match these filters.{' '}
              <button type="button" className="lnk-btn" onClick={resetFilters}>
                Clear filters
              </button>
            </p>
          ) : (
            <div
              className="table-scroll"
              role="region"
              aria-label="Investment account statement"
              tabIndex={0}
            >
              <table
                className="ledger-table statement-table"
                aria-label="Investment account statement"
              >
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Entry</th>
                    <th className="num">Amount</th>
                    <th className="num">Invested</th>
                    <th className="num">Value after</th>
                    {active && (
                      <th>
                        <span className="sr-only">Actions</span>
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {statementRows.map((item) => {
                    const delta = item.amount_delta_paise;
                    const amountClass =
                      item.kind === 'redemption' || (item.kind === 'value_update' && delta < 0)
                        ? 'debit'
                        : item.kind === 'value_update' && delta > 0
                          ? 'credit'
                          : '';
                    const amountText =
                      delta > 0
                        ? `+${formatInr(delta)}`
                        : delta < 0
                          ? `−${formatInr(Math.abs(delta))}`
                          : formatInr(0);
                    return (
                      <tr key={item.id}>
                        <td className="fig">{formatDate(item.on)}</td>
                        <td className="statement-entry">
                          <div>{investmentKindLabel(item.kind)}</div>
                          {item.kind === 'value_update' && (
                            <div className="muted statement-note">
                              new value {formatInr(item.amount_paise)}
                            </div>
                          )}
                          {item.kind === 'value_update' &&
                            item.units &&
                            item.nav_paise && (
                              <div className="muted statement-note">
                                {item.units} units ×{' '}
                                {formatNavPaiseRupees(item.nav_paise)}/unit
                              </div>
                            )}
                          {item.kind === 'redemption' && item.realised_gain_paise !== 0 && (
                            <div className="muted statement-note">
                              realised {item.realised_gain_paise > 0 ? 'gain' : 'loss'}{' '}
                              {formatInr(Math.abs(item.realised_gain_paise))}
                            </div>
                          )}
                          {item.note && <div className="muted statement-note">{item.note}</div>}
                        </td>
                        <td className={`fig num ${amountClass}`}>{amountText}</td>
                        <td className="fig num">{formatInr(item.invested_after_paise)}</td>
                        <td className="fig num" style={{ fontWeight: 600 }}>
                          {formatInr(item.value_after_paise)}
                        </td>
                        {active && (
                          <td className="statement-actions">
                            {!(
                              item.kind === 'value_update' &&
                              item.units &&
                              item.nav_paise
                            ) && (
                              <button
                                type="button"
                                className="lnk-btn"
                                onClick={() => startEdit(item)}
                              >
                                Edit
                              </button>
                            )}
                            <button
                              type="button"
                              className="lnk-btn"
                              onClick={() => {
                                setNotice(null);
                                setEditError(null);
                                setEditingTxn(null);
                                setConfirmTxnId(item.id);
                                setFormNotice(null);
                              }}
                            >
                              Remove
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {statementRows.length > 0 && (
            <p className="hint statement-count">
              Showing {statementRows.length} of {summary.transactions.length} entries.
            </p>
          )}

          {active && confirmTxnId !== null && (
            <section className="panel">
              <h3 className="serif form-subhead">Remove this ledger entry?</h3>
              <p className="panel-intro">
                Its effect on invested cost, account value and returns will be reversed, and later
                entries rechecked. This cannot be undone.
              </p>
              {editError && <ErrorNote message={editError} />}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    const item = summary.transactions.find((txn) => txn.id === confirmTxnId);
                    if (item) void removeTxn(item);
                  }}
                  disabled={rowBusy !== null}
                >
                  {rowBusy !== null ? 'Removing…' : 'Remove entry'}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => {
                    setConfirmTxnId(null);
                    setEditError(null);
                  }}
                  disabled={rowBusy !== null}
                >
                  Cancel
                </button>
              </div>
            </section>
          )}

          {active && editingTxn && (
            <section className="panel">
              <h3 className="serif form-subhead">Edit ledger entry</h3>
              <form className="form" onSubmit={saveEdit} noValidate>
                <div className="form-grid">
                  <Field label="Entry type" htmlFor="investment-edit-kind">
                    <select
                      id="investment-edit-kind"
                      className="input"
                      value={editKind}
                      onChange={(event) => {
                        setEditKind(event.target.value as InvestmentTransactionKind);
                        setEditError(null);
                      }}
                    >
                      <option value="investment">Investment (contribution)</option>
                      <option value="redemption">Redemption (withdrawal)</option>
                      <option value="value_update" disabled={Boolean(summaryUnits)}>
                        {summaryUnits
                          ? 'Value update (use Units & NAV above)'
                          : 'Value update (interest / market growth)'}
                      </option>
                    </select>
                  </Field>
                  <Field
                    label={investmentAmountFieldLabel(editKind)}
                    htmlFor="investment-edit-amount"
                    hint={investmentAmountHint(editKind)}
                  >
                    <input
                      id="investment-edit-amount"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={editAmount}
                      onChange={(event) => setEditAmount(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                  <Field label="Date" htmlFor="investment-edit-date">
                    <input
                      id="investment-edit-date"
                      className="input"
                      type="date"
                      value={editDate}
                      onChange={(event) => setEditDate(event.target.value)}
                    />
                  </Field>
                  <Field label="Note" htmlFor="investment-edit-note" hint="Optional.">
                    <input
                      id="investment-edit-note"
                      className="input"
                      type="text"
                      value={editNote}
                      onChange={(event) => setEditNote(event.target.value)}
                      autoComplete="off"
                    />
                  </Field>
                </div>
                {editError && <ErrorNote message={editError} />}
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={editBusy}>
                    {editBusy ? 'Saving…' : 'Save entry'}
                  </button>
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => {
                      setEditingTxn(null);
                      setEditError(null);
                    }}
                    disabled={editBusy}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            </section>
          )}

          {active && (
            <section className="panel">
              <h3 className="serif form-subhead">Add a ledger entry</h3>
              <p className="panel-intro">
                {summaryUnits && summaryNavPaise
                  ? 'Invest each month or redeem part or all of the balance. Current value updates are recorded from units and NAV above; you can edit or remove contribution and redemption entries later.'
                  : 'Invest each month, redeem part or all of the balance, or update the current value when interest or market movement changes it. You can edit or remove entries later.'}
              </p>
              <form className="form" onSubmit={handleSubmit} noValidate>
                <div className="form-grid">
                  <Field label="Entry type" htmlFor="investment-kind">
                    <select
                      id="investment-kind"
                      className="input"
                      value={kind}
                      onChange={(event) =>
                        changeKind(event.target.value as InvestmentTransactionKind)
                      }
                    >
                      <option value="investment">Investment (contribution)</option>
                      <option value="redemption">Redemption (withdrawal)</option>
                      <option value="value_update" disabled={Boolean(summaryUnits)}>
                        {summaryUnits
                          ? 'Value update (use Units & NAV above)'
                          : 'Value update (interest / market growth)'}
                      </option>
                    </select>
                  </Field>
                  <Field
                    label={investmentAmountFieldLabel(kind)}
                    htmlFor="investment-amount"
                    hint={investmentAmountHint(kind)}
                  >
                    <input
                      id="investment-amount"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      value={amount}
                      onChange={(event) => setAmount(event.target.value)}
                      placeholder={
                        kind === 'investment'
                          ? 'e.g. 10000'
                          : kind === 'redemption'
                            ? 'e.g. 25000'
                            : 'e.g. 125000'
                      }
                      autoComplete="off"
                    />
                  </Field>
                  <Field
                    label="Date"
                    htmlFor="investment-date"
                    hint="Optional. Defaults to today; cannot be in the future."
                  >
                    <input
                      id="investment-date"
                      className="input"
                      type="date"
                      value={onDate}
                      onChange={(event) => setOnDate(event.target.value)}
                    />
                  </Field>
                  <Field label="Note" htmlFor="investment-note" hint="Optional.">
                    <input
                      id="investment-note"
                      className="input"
                      type="text"
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      placeholder={
                        kind === 'investment'
                          ? 'e.g. Monthly contribution'
                          : kind === 'redemption'
                            ? 'e.g. Partial withdrawal'
                            : 'e.g. Annual interest / statement value'
                      }
                      autoComplete="off"
                    />
                  </Field>
                </div>
                {formError && <ErrorNote message={formError} />}
                {formNotice && <Notice>{formNotice}</Notice>}
                <div className="form-actions">
                  <button type="submit" className="btn" disabled={busy}>
                    {busy
                      ? 'Recording…'
                      : kind === 'investment'
                        ? 'Add investment'
                        : kind === 'redemption'
                          ? 'Redeem'
                          : 'Update value'}
                  </button>
                </div>
              </form>
            </section>
          )}
            </>
          )}
        </>
      )}
    </section>
  );
}

export function EditAssetForm({
  asset,
  onSaved,
  onCancel,
  focusOwnership = false,
}: {
  asset: Asset;
  onSaved: (asset: Asset) => void;
  onCancel: () => void;
  focusOwnership?: boolean;
}) {
  const { data: owners } = useApi(() => api.listOwners(), []);
  const { data: metalRates } = useApi<MetalRates | null>(async () => {
    try {
      return await api.latestMetalRates();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }, []);
  const initialOwnerEntries = Object.entries(asset.owner_allocations ?? {});
  const initialOwnerRows: OwnerShareRow[] = initialOwnerEntries.map(([ownerName, share], index) => ({
    key: index,
    owner: ownerName,
    share: String(share),
  }));
  const [ownerRows, setOwnerRows] = useState<OwnerShareRow[]>(() =>
    initialOwnerRows.length > 0
      ? initialOwnerRows
      : [{ key: 0, owner: '', share: '100' }],
  );
  const [ownersDirty, setOwnersDirty] = useState(false);
  const nextOwnerKey = useRef(Math.max(initialOwnerRows.length, 1));
  const ownershipFieldsetRef = useRef<HTMLFieldSetElement>(null);
  const [name, setName] = useState(asset.name);
  const [category, setCategory] = useState<AssetCategory>(asset.category as AssetCategory);
  const initialClassOverride = asset.details?.asset_class;
  const [assetClassOverride, setAssetClassOverride] = useState<'' | AssetClass>(
    typeof initialClassOverride === 'string' &&
      ASSET_CLASSES.some((option) => option.value === initialClassOverride)
      ? (initialClassOverride as AssetClass)
      : '',
  );
  const [acquiredOn, setAcquiredOn] = useState(asset.acquired_on ?? '');
  const [notes, setNotes] = useState(asset.notes ?? '');
  const [invested, setInvested] = useState(
    asset.category === 'jewellery' && asset.invested_paise <= 0
      ? ''
      : paiseToRupeesInput(asset.invested_paise),
  );
  const [current, setCurrent] = useState(paiseToRupeesInput(asset.current_value_paise));
  const [metalType, setMetalType] = useState(() => {
    const value = asset.details?.metal_type;
    return typeof value === 'string' && ['gold', 'silver', 'platinum'].includes(value)
      ? value
      : 'gold';
  });
  const [quality, setQuality] = useState(() => {
    const initialMetal =
      typeof asset.details?.metal_type === 'string' &&
      ['gold', 'silver', 'platinum'].includes(asset.details.metal_type)
        ? asset.details.metal_type
        : 'gold';
    const value = asset.details?.quality;
    const allowed = jewelleryQualities(initialMetal);
    if (typeof value === 'string' && allowed.some((option) => option.value === value)) {
      return value;
    }
    return initialMetal === 'gold' ? '22K' : initialMetal === 'silver' ? '999' : '950';
  });
  const initialWeight = detailNumber(asset.details, 'weight_gms');
  const [weight, setWeight] = useState(initialWeight !== null ? String(initialWeight) : '');
  const [basePrice, setBasePrice] = useState(
    paiseToRupeesInput(detailNumber(asset.details, 'base_price_paise') ?? asset.invested_paise),
  );
  const [registration, setRegistration] = useState(() => {
    const value = detailNumber(asset.details, 'registration_paise');
    return value && value > 0 ? paiseToRupeesInput(value) : '';
  });
  const [brokerage, setBrokerage] = useState(() => {
    const value = detailNumber(asset.details, 'brokerage_paise');
    return value && value > 0 ? paiseToRupeesInput(value) : '';
  });
  const [area, setArea] = useState(() => {
    const value = detailNumber(asset.details, 'area_sqft');
    return value !== null ? String(value) : '';
  });
  const [rate, setRate] = useState(() => {
    const value = detailNumber(asset.details, 'rate_paise_per_sqft');
    return value !== null && value > 0 ? paiseToRupeesInput(value) : '';
  });
  const existingRateHistory = parseRateHistory(asset.details?.rate_history);
  const initialGrams = detailNumber(asset.details, 'grams');
  const initialPurity = typeof asset.details?.purity === 'string' ? asset.details.purity : '';
  const [grams, setGrams] = useState(initialGrams !== null ? String(initialGrams) : '');
  const [purity, setPurity] = useState(() => {
    if (asset.category !== 'gold' && asset.category !== 'silver') return '999';
    return purityOptions(asset.category).some((option) => option.value === initialPurity)
      ? initialPurity
      : '999';
  });
  const initialDepositCategory: DepositCategory | null =
    asset.category === 'fd' || asset.category === 'rd' ? asset.category : null;
  const initialDepositSummary = initialDepositCategory
    ? computeDepositSummary(asset.details, initialDepositCategory, todayKolkata())
    : null;
  const initialDepositAmountKey =
    asset.category === 'rd'
      ? 'monthly_installment_paise'
      : asset.category === 'fd'
        ? 'principal_paise'
        : asset.details?.monthly_installment_paise !== undefined &&
            asset.details?.principal_paise === undefined
          ? 'monthly_installment_paise'
          : 'principal_paise';
  const initialDepositAmount = detailNumber(asset.details, initialDepositAmountKey);
  const [useDepositTerms, setUseDepositTerms] = useState(Boolean(initialDepositSummary));
  const [depositAmount, setDepositAmount] = useState(() =>
    initialDepositAmount !== null ? paiseToRupeesInput(initialDepositAmount) : '',
  );
  const [depositRate, setDepositRate] = useState(() => {
    const raw = asset.details?.annual_rate_pct;
    return typeof raw === 'string' || typeof raw === 'number' ? String(raw) : '';
  });
  const [depositStartOn, setDepositStartOn] = useState(() => {
    const raw = asset.details?.start_on;
    return typeof raw === 'string' && raw ? raw : (asset.acquired_on ?? '');
  });
  const [depositTenure, setDepositTenure] = useState(() => {
    const raw = detailNumber(asset.details, 'tenure_months');
    return raw !== null ? String(raw) : '';
  });
  const [depositCompounding, setDepositCompounding] = useState<CompoundingFrequency>(() => {
    const raw = asset.details?.compounding_frequency;
    return COMPOUNDING_OPTIONS.some((option) => option.value === raw)
      ? (raw as CompoundingFrequency)
      : DEFAULT_COMPOUNDING_FREQUENCY;
  });
  const [depositPayout, setDepositPayout] = useState<PayoutFrequency>(() => {
    if (asset.category === 'rd') return 'cumulative';
    const raw = asset.details?.payout_frequency;
    return PAYOUT_OPTIONS.some((option) => option.value === raw)
      ? (raw as PayoutFrequency)
      : DEFAULT_PAYOUT_FREQUENCY;
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!focusOwnership) return;
    const fieldset = ownershipFieldsetRef.current;
    if (!fieldset) return;
    fieldset.scrollIntoView({ block: 'center' });
    const frame = window.requestAnimationFrame(() => {
      fieldset.querySelector<HTMLElement>('select, input')?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [focusOwnership]);

  const isRealEstate = category === 'real_estate';
  const isBusiness = category === 'business';
  const isMetal = category === 'gold' || category === 'silver';
  const isJewellery = category === 'jewellery';
  const isDeposit = category === 'fd' || category === 'rd';
  const depositCategory = (isDeposit ? category : 'fd') as DepositCategory;
  const isDepositTerms = isDeposit && useDepositTerms;
  const isInvestment = isInvestmentLedgerCategory(category);
  const isCash = category === 'cash';
  const isSold = asset.status === 'sold';
  const metalLots = Array.isArray(asset.details?.metal_purchases)
    ? asset.details.metal_purchases
    : [];
  const hasMultipleMetalLots = isMetal && metalLots.length > 1;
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
  const categoryLocked =
    asset.category === 'business' || isInvestmentLedgerCategory(asset.category);
  const categoryOptions = categoryLocked
    ? ASSET_CATEGORIES.filter((option) => option.value === asset.category)
    : ASSET_CATEGORIES.filter(
        (option) =>
          option.value !== 'business' && !isInvestmentLedgerCategory(option.value),
      );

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
  const jewelleryBuyPaise = isJewellery
    ? invested.trim() === ''
      ? 0
      : rupeesToPaise(invested)
    : null;

  const parsedBase = basePrice.trim() === '' ? null : rupeesToPaise(basePrice);
  const parsedRegistration = registration.trim() === '' ? 0 : rupeesToPaise(registration);
  const parsedBrokerage = brokerage.trim() === '' ? 0 : rupeesToPaise(brokerage);
  const totalCost =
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

  const depositToday = todayKolkata();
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
    ? computeDepositSummary(depositPreviewDetails, depositCategory, depositToday)
    : null;

  const initialOwnerNames = new Set(initialOwnerEntries.map(([ownerName]) => ownerName));
  const ownerOptions = (owners ?? []).filter(
    (option) => option.active || initialOwnerNames.has(option.name),
  );
  for (const [ownerName] of initialOwnerEntries) {
    if (!ownerOptions.some((option) => option.name === ownerName)) {
      ownerOptions.push({ id: -1, name: ownerName, active: false });
    }
  }
  const singleUnassigned = ownerRows.length === 1 && ownerRows[0].owner.trim() === '';
  const ownerShareValues = ownerRows.map((row) => parseWholePercent(row.share));
  const ownershipTotal = ownerShareValues.reduce<number>(
    (sum, value) => sum + (value ?? 0),
    0,
  );
  const hasDuplicateOwners =
    new Set(
      ownerRows
        .map((row) => row.owner.trim().toLowerCase())
        .filter((name) => name !== ''),
    ).size !== ownerRows.filter((row) => row.owner.trim() !== '').length;
  const ownershipInvalid =
    !singleUnassigned &&
    (ownerRows.some(
      (row, index) => row.owner.trim() === '' || ownerShareValues[index] === null,
    ) ||
      hasDuplicateOwners);
  const ownershipComplete =
    singleUnassigned || (!ownershipInvalid && ownershipTotal === 100);
  const ownershipStatusMessage = singleUnassigned
    ? 'Unassigned — household net worth includes this asset; member views exclude it.'
    : ownershipInvalid
      ? 'Choose a family member and a whole-number share from 1 to 100 for each row.'
      : ownershipTotal === 100
        ? 'Total: 100% — fully allocated.'
        : ownershipTotal < 100
          ? `Total: ${ownershipTotal}% — ${100 - ownershipTotal}% left to allocate.`
          : `Total: ${ownershipTotal}% — ${ownershipTotal - 100}% over 100%.`;
  const usedOwnerNames = new Set(
    ownerRows
      .map((row) => row.owner.trim().toLowerCase())
      .filter((name) => name !== ''),
  );
  const availableOwnerOptions = ownerOptions.filter(
    (option) => option.active && !usedOwnerNames.has(option.name.trim().toLowerCase()),
  );
  const canAddOwner =
    ownerRows.every((row) => row.owner.trim() !== '') &&
    availableOwnerOptions.length > 0;

  function markOwnersChanged(nextRows: OwnerShareRow[]) {
    setOwnerRows(nextRows);
    setOwnersDirty(true);
    setError(null);
  }

  function updateOwnerRow(key: number, patch: Partial<OwnerShareRow>) {
    markOwnersChanged(
      ownerRows.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );
  }

  function addOwnerRow() {
    if (busy || !canAddOwner) return;
    const nextOwner = availableOwnerOptions[0]?.name ?? '';
    const remaining = 100 - ownershipTotal;
    const newKey = nextOwnerKey.current;
    nextOwnerKey.current += 1;
    const newRow: OwnerShareRow = {
      key: newKey,
      owner: nextOwner,
      share: ownershipTotal > 0 && remaining > 0 ? String(remaining) : '',
    };
    const newIndex = ownerRows.length;
    markOwnersChanged([...ownerRows, newRow]);
    window.requestAnimationFrame(() => {
      document.getElementById(ownerSelectId(newIndex))?.focus();
    });
  }

  function removeOwnerRow(index: number) {
    if (busy) return;
    const remaining = ownerRows.filter((_, rowIndex) => rowIndex !== index);
    let nextRows: OwnerShareRow[];
    if (remaining.length === 0) {
      nextOwnerKey.current += 1;
      nextRows = [{ key: nextOwnerKey.current, owner: '', share: '100' }];
    } else if (remaining.length === 1 && remaining[0].owner.trim() !== '') {
      nextRows = [{ ...remaining[0], share: '100' }];
    } else {
      nextRows = remaining;
    }
    markOwnersChanged(nextRows);
    window.requestAnimationFrame(() => {
      document.getElementById(ownerSelectId(0))?.focus();
    });
  }

  function makeUnassigned() {
    if (busy) return;
    const nextKey = nextOwnerKey.current;
    nextOwnerKey.current += 1;
    markOwnersChanged([{ key: nextKey, owner: '', share: '100' }]);
    window.requestAnimationFrame(() => {
      document.getElementById(ownerSelectId(0))?.focus();
    });
  }

  function ownershipAllocationsForSubmit(): Record<string, number> | null {
    if (!ownersDirty) return null;
    if (singleUnassigned) return {};
    for (let index = 0; index < ownerRows.length; index++) {
      const row = ownerRows[index];
      if (row.owner.trim() === '') {
        setError('Choose a family member for each ownership row, or mark the asset unassigned.');
        const id = ownerSelectId(index);
        window.requestAnimationFrame(() => document.getElementById(id)?.focus());
        return null;
      }
    }
    const seen = new Set<string>();
    for (let index = 0; index < ownerRows.length; index++) {
      const row = ownerRows[index];
      const key = row.owner.trim().toLowerCase();
      if (seen.has(key)) {
        setError('Each owner can only appear once in the ownership split.');
        const id = ownerSelectId(index);
        window.requestAnimationFrame(() => document.getElementById(id)?.focus());
        return null;
      }
      seen.add(key);
    }
    for (let index = 0; index < ownerRows.length; index++) {
      if (ownerShareValues[index] === null) {
        setError('Enter each owner\'s share as a whole-number percentage from 1 to 100.');
        const id = shareInputId(index);
        window.requestAnimationFrame(() => document.getElementById(id)?.focus());
        return null;
      }
    }
    if (ownershipTotal !== 100) {
      setError(
        `Owner shares must total 100% (currently ${ownershipTotal}%). Adjust the percentages before saving.`,
      );
      const id = shareInputId(0);
      window.requestAnimationFrame(() => document.getElementById(id)?.focus());
      return null;
    }
    return Object.fromEntries(
      ownerRows.map((row, index) => [row.owner, ownerShareValues[index] as number]),
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Enter a name for the asset.');
      return;
    }

    const ownerAllocations = ownershipAllocationsForSubmit();
    if (ownerAllocations === null && ownersDirty) {
      return;
    }

    const body: AssetUpdateInput = {
      name: trimmedName,
      ...(isSold ? {} : { category }),
      acquired_on: acquiredOn || null,
      notes: notes.trim(),
    };
    if (ownerAllocations !== null) body.owner_allocations = ownerAllocations;
    const classDetails: Record<string, unknown> = assetClassOverride
      ? { asset_class: assetClassOverride }
      : {};

    if (isSold) {
      // Sold assets accept metadata-only edits; the server locks value/details fields.
    } else if (isRealEstate) {
      const base = rupeesToPaise(basePrice);
      if (base === null || base <= 0) {
        setError('Enter the property price in rupees, for example 4500000.');
        return;
      }
      const reg = registration.trim() === '' ? 0 : rupeesToPaise(registration);
      if (reg === null || reg < 0) {
        setError('Enter registration charges in rupees, or leave the field blank.');
        return;
      }
      const brok = brokerage.trim() === '' ? 0 : rupeesToPaise(brokerage);
      if (brok === null || brok < 0) {
        setError('Enter brokerage in rupees, or leave the field blank.');
        return;
      }
      let areaValue: number | null = null;
      if (area.trim() !== '') {
        areaValue = parseAreaSqft(area);
        if (areaValue === null) {
          setError(
            'Enter the area in sq.ft as a positive number (up to 10,000,000 and 6 decimals), or leave it blank.',
          );
          return;
        }
      }
      const total = base + reg + brok;
      // Real-estate details PATCH merges into stored details; explicit null clears a key.
      const details: Record<string, unknown> = {
        ...classDetails,
        base_price_paise: base,
        registration_paise: reg,
        brokerage_paise: brok,
        area_sqft: areaValue,
        rate_paise_per_sqft: null,
      };
      if (!assetClassOverride) details.asset_class = null;
      if (existingRateHistory.length > 0) details.rate_history = existingRateHistory;
      if (rateEntered) {
        if (parsedRatePaise === null) {
          setError(
            'Enter the current rate in rupees per sq.ft, for example 5000, or leave it blank.',
          );
          return;
        }
        if (areaValue === null) {
          setError('Enter the area in sq.ft to value the property from a current rate.');
          return;
        }
        if (computedRateValue === null) {
          setError('Area × rate is too large; check the area and current rate.');
          return;
        }
        details.rate_paise_per_sqft = parsedRatePaise;
        body.invested_paise = total;
        // Rate-driven value is calculated by the server from area × rate.
        body.details = details;
      } else {
        const currentPaise = current.trim() === '' ? total : rupeesToPaise(current);
        if (currentPaise === null || currentPaise < 0) {
          setError('Enter the current value in rupees, for example 650000.');
          return;
        }
        body.invested_paise = total;
        body.current_value_paise = currentPaise;
        body.details = details;
      }
    } else if (isDeposit && isDepositTerms) {
      if (
        depositAmountPaise === null ||
        depositAmountPaise <= 0 ||
        depositAmountPaise > MAX_DEPOSIT_AMOUNT_PAISE
      ) {
        setError(
          depositCategory === 'fd'
            ? 'Enter the deposit amount in rupees, for example 100000.'
            : 'Enter the monthly installment in rupees, for example 5000.',
        );
        return;
      }
      const rateValue = parseDepositRatePct(depositRate);
      if (rateValue === null) {
        setError('Enter an annual interest rate between 0 and 100, up to 4 decimals, e.g. 7.25.');
        return;
      }
      const startValue = parseIsoDate(depositStartOn);
      if (startValue === null) {
        setError('Enter the deposit start date.');
        return;
      }
      if (startValue > depositToday) {
        setError('Start date cannot be in the future.');
        return;
      }
      const tenureValue = parseTenureMonths(depositTenure);
      if (tenureValue === null) {
        setError('Enter the tenure as a whole number of months from 1 to 600.');
        return;
      }
      const payoutValue: PayoutFrequency =
        depositCategory === 'rd' ? 'cumulative' : depositPayout;
      const compoundingValue: CompoundingFrequency =
        payoutValue === 'periodic' ? 'simple' : depositCompounding;
      const details: Record<string, unknown> = {
        asset_class: assetClassOverride || null,
        [depositCategory === 'rd' ? 'monthly_installment_paise' : 'principal_paise']:
          depositAmountPaise,
        annual_rate_pct: rateValue,
        start_on: startValue,
        tenure_months: tenureValue,
        compounding_frequency: compoundingValue,
        payout_frequency: payoutValue,
      };
      const summary = computeDepositSummary(details, depositCategory, depositToday);
      if (summary === null) {
        setError(
          'Check the deposit terms: the maturity value is too large or the terms are invalid.',
        );
        return;
      }
      body.invested_paise = summary.invested_paise;
      body.acquired_on = startValue;
      body.details = details;
    } else if (isJewellery) {
      if (weightValue === null) {
        setError('Enter the weight in grams as a positive number, for example 10.');
        return;
      }
      if (!jewelleryQualities(metalType).some((option) => option.value === quality)) {
        setError('Choose a quality for the selected metal.');
        return;
      }
      const buyPaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
      if (buyPaise === null || buyPaise < 0 || (invested.trim() !== '' && buyPaise <= 0)) {
        setError('Enter the buy price in rupees, or leave it blank.');
        return;
      }
      body.invested_paise = buyPaise;
      body.details = {
        ...classDetails,
        asset_class: assetClassOverride || null,
        metal_type: metalType,
        quality,
        weight_gms: weightValue,
      };
    } else if (isMetal) {
      if (gramsValue === null) {
        setError('Enter the weight in grams as a positive number, for example 10.');
        return;
      }
      if (!purityOptions(category).some((option) => option.value === purity)) {
        setError('Choose a purity for this metal.');
        return;
      }
      const purchasePaise = invested.trim() === '' ? 0 : rupeesToPaise(invested);
      if (purchasePaise === null || purchasePaise <= 0) {
        setError('Enter the purchase price in rupees, for example 84000.');
        return;
      }
      body.invested_paise = purchasePaise;
      body.details = { ...classDetails, grams: gramsValue, purity };
    } else if (isCash) {
      const cashPaise = current.trim() === '' ? 0 : rupeesToPaise(current);
      if (cashPaise === null || cashPaise < 0) {
        setError('Enter the cash balance in rupees, for example 5000.');
        return;
      }
      body.invested_paise = cashPaise;
      body.current_value_paise = cashPaise;
      body.details = { ...classDetails };
    } else if (!isBusiness && !isInvestment) {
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
      body.invested_paise = investedPaise;
      body.current_value_paise = currentPaise;
      const preservingDepositDetails =
        !isDeposit && (asset.category === 'fd' || asset.category === 'rd');
      body.details = isDeposit
        ? {
            ...classDetails,
            asset_class: assetClassOverride || null,
            principal_paise: null,
            monthly_installment_paise: null,
            annual_rate_pct: null,
            start_on: null,
            tenure_months: null,
            maturity_on: null,
            compounding_frequency: null,
            payout_frequency: null,
          }
        : preservingDepositDetails
          ? {
              ...(asset.details ?? {}),
              asset_class: assetClassOverride || null,
            }
          : { ...classDetails };
    } else {
      // Business and investment accounts derive invested/value from their ledgers.
      body.details = { ...classDetails };
    }

    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateAsset(asset.id, body);
      onSaved(updated);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  const copy = assetEditCopy(category, asset.status);
  const showAcquiredField =
    !isBusiness &&
    !isInvestment &&
    !isCash &&
    !hasMultipleMetalLots &&
    (!(isDepositTerms && !isSold) || isSold);

  return (
    <section className="panel edit-panel">
      <h2 className="serif" tabIndex={-1}>
        Edit asset
      </h2>
      <p className="panel-intro edit-panel-intro">{copy.intro}</p>

      <form className="form edit-form" onSubmit={handleSubmit} noValidate>
        <section className="edit-form-section" aria-labelledby="edit-asset-basics-title">
          <div className="edit-form-section-head">
            <h3 id="edit-asset-basics-title" className="serif form-subhead">
              Basic details
            </h3>
            <p className="hint">Name this asset and choose how it is grouped.</p>
          </div>
          <div className="form-grid">
            <Field label="Name" htmlFor="edit-asset-name">
              <input
                id="edit-asset-name"
                className="input"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                autoComplete="off"
              />
            </Field>
            {!isSold && (
              <>
                <Field
                  label="Category"
                  htmlFor="edit-asset-category"
                  hint={
                    categoryLocked
                      ? 'Ledger-backed categories (business and investment accounts) cannot be changed.'
                      : 'Changing category switches the value fields below to match.'
                  }
                >
                  <select
                    id="edit-asset-category"
                    className="input"
                    value={category}
                    disabled={categoryLocked}
                    onChange={(event) => {
                      const next = event.target.value as AssetCategory;
                      const wasDeposit = category === 'fd' || category === 'rd';
                      setCategory(next);
                      if (next === 'fd' || next === 'rd') {
                        if (!wasDeposit) setUseDepositTerms(true);
                        if (next === 'rd') setDepositPayout('cumulative');
                      }
                      if (
                        (next === 'gold' || next === 'silver') &&
                        !purityOptions(next).some((option) => option.value === purity)
                      ) {
                        setPurity('999');
                      }
                      if (next === 'jewellery') {
                        const nextQualities = jewelleryQualities(metalType);
                        if (!nextQualities.some((option) => option.value === quality)) {
                          setQuality(
                            metalType === 'silver'
                              ? '999'
                              : metalType === 'platinum'
                                ? '950'
                                : '22K',
                          );
                        }
                      }
                    }}
                  >
                    {categoryOptions.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field
                  label="Asset class (for charts)"
                  htmlFor="edit-asset-class"
                  hint="Used in allocation charts. Auto follows the category."
                >
                  <select
                    id="edit-asset-class"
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
              </>
            )}
            {showAcquiredField && (
              <Field
                label={isJewellery ? 'Purchase date' : 'Acquired on'}
                htmlFor="edit-asset-acquired"
                hint={
                  isJewellery
                    ? 'Optional. Used for XIRR when a buy price is also entered.'
                    : needsAcquiredDate
                      ? 'Needed for XIRR. Enter the original purchase date.'
                      : 'Optional.'
                }
              >
                <input
                  id="edit-asset-acquired"
                  className="input"
                  type="date"
                  value={acquiredOn}
                  onChange={(event) => setAcquiredOn(event.target.value)}
                />
              </Field>
            )}
          </div>
        </section>

        <section className="edit-form-section" aria-label="Ownership">
        <fieldset
          ref={ownershipFieldsetRef}
          className="ownership-editor"
          aria-describedby="edit-asset-ownership-status"
        >
          <legend>Ownership</legend>
          <p className="hint ownership-intro">
            Assign household family members and whole-number shares totaling 100%, or leave one
            row Unassigned to keep this asset only in the household total.
          </p>
          {ownerRows.map((row, index) => {
            const ownerId = ownerSelectId(index);
            const shareId = shareInputId(index);
            const rowOptions = ownerOptions.slice();
            if (row.owner && !rowOptions.some((option) => option.name === row.owner)) {
              rowOptions.push({ id: -1, name: row.owner, active: false });
            }
            const rowUnassigned = ownerRows.length === 1 && row.owner.trim() === '';
            return (
              <div className="ownership-row" key={row.key}>
                <Field
                  label={ownerRows.length === 1 ? 'Family member' : `Family member ${index + 1}`}
                  htmlFor={ownerId}
                >
                  <select
                    id={ownerId}
                    className="input"
                    value={row.owner}
                    disabled={busy}
                    onChange={(event) =>
                      updateOwnerRow(row.key, { owner: event.target.value })
                    }
                  >
                    {ownerRows.length === 1 && <option value="">Unassigned</option>}
                    {rowOptions.map((option) => (
                      <option key={`${option.id}-${option.name}`} value={option.name}>
                        {option.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field
                  label={ownerRows.length === 1 ? 'Share (%)' : `Share ${index + 1} (%)`}
                  htmlFor={shareId}
                >
                  <input
                    id={shareId}
                    className="input fig ownership-share"
                    type="text"
                    inputMode="numeric"
                    pattern="[0-9]*"
                    value={row.share}
                    disabled={busy || rowUnassigned}
                    onChange={(event) =>
                      updateOwnerRow(row.key, { share: event.target.value })
                    }
                    placeholder="e.g. 60"
                    autoComplete="off"
                  />
                </Field>
                <button
                  type="button"
                  className="btn-quiet ownership-remove"
                  aria-label={`Remove family member ${index + 1}`}
                  onClick={() => removeOwnerRow(index)}
                  disabled={busy || rowUnassigned}
                >
                  Remove
                </button>
              </div>
            );
          })}
          <p
            id="edit-asset-ownership-status"
            className={`ownership-total${
              singleUnassigned
                ? ''
                : ownershipComplete
                  ? ' is-complete'
                  : ' is-incomplete'
            }`}
            role="status"
            aria-live="polite"
          >
            {ownershipStatusMessage}
          </p>
          <div className="ownership-actions">
            <button
              type="button"
              className="btn-quiet"
              onClick={addOwnerRow}
              disabled={busy || !canAddOwner}
            >
              Add owner
            </button>
            {!singleUnassigned && (
              <button
                type="button"
                className="lnk-btn"
                onClick={makeUnassigned}
                disabled={busy}
              >
                Make unassigned
              </button>
            )}
            {ownerRows.every((row) => row.owner.trim() !== '') &&
              availableOwnerOptions.length === 0 && (
                <span className="hint ownership-no-more">
                  Add family members in Settings to split with more owners.
                </span>
              )}
          </div>
        </fieldset>
        </section>

        {!isSold && (
          <section className="edit-form-section" aria-labelledby="edit-asset-details-title">
            <div className="edit-form-section-head">
              <h3 id="edit-asset-details-title" className="serif form-subhead">
                {copy.detailsHeading}
              </h3>
              <p className="hint">{copy.detailsHint}</p>
            </div>

            {(isBusiness || isInvestment) && (
              <p className="edit-note">
                {isBusiness
                  ? 'The business value and capital invested come from its capital-account statement in the Business workspace. Edit opening entries there to change dates or amounts.'
                  : `The invested cost and current value come from the investment ledger. Add, edit or remove investments, redemptions and value updates in the investment panels. XIRR uses those entry dates.${
                      category === 'stocks' || category === 'mutual_funds'
                        ? ' For stocks and mutual funds, update units and NAV from the Units & NAV panel.'
                        : ''
                    }`}
              </p>
            )}

            {(isJewellery || isMetal || isDeposit || isRealEstate || (!isBusiness && !isInvestment)) && (
              <div className="form-grid">
                {isJewellery && (
                  <JewelleryFields
                    metalType={metalType}
                    onMetalTypeChange={setMetalType}
                    quality={quality}
                    onQualityChange={setQuality}
                    weight={weight}
                    onWeightChange={setWeight}
                    idPrefix="edit-asset-jewellery"
                  />
                )}
                {isMetal && (
                  <MetalFields
                    category={category}
                    grams={grams}
                    onGramsChange={setGrams}
                    purity={purity}
                    onPurityChange={setPurity}
                    idPrefix="edit-asset-metal"
                    gramsReadOnly={hasMultipleMetalLots}
                    gramsHint={
                      hasMultipleMetalLots
                        ? 'Total from purchase entries on the asset page.'
                        : undefined
                    }
                  />
                )}
                {isDeposit && (
                  <DepositFields
                    category={depositCategory}
                    useTerms={useDepositTerms}
                    onUseTermsChange={(value) => {
                      setUseDepositTerms(value);
                      setError(null);
                      if (!value && depositPreview) {
                        setInvested(paiseToRupeesInput(depositPreview.invested_paise));
                        setCurrent(paiseToRupeesInput(depositPreview.current_value_paise));
                        if (depositStartOn) setAcquiredOn(depositStartOn);
                      }
                    }}
                    amount={depositAmount}
                    onAmountChange={setDepositAmount}
                    rate={depositRate}
                    onRateChange={setDepositRate}
                    startOn={depositStartOn}
                    onStartOnChange={setDepositStartOn}
                    tenureMonths={depositTenure}
                    onTenureMonthsChange={setDepositTenure}
                    compounding={depositCompounding}
                    onCompoundingChange={setDepositCompounding}
                    payout={depositCategory === 'rd' ? 'cumulative' : depositPayout}
                    onPayoutChange={(value) => {
                      setDepositPayout(value);
                      if (value === 'periodic') setDepositCompounding('simple');
                    }}
                    summary={depositPreview}
                    maturityOnPreview={depositMaturityPreview}
                    idPrefix="edit-asset-deposit"
                    disabled={busy}
                  />
                )}

                {isRealEstate && (
                  <>
                    <Field label="Property price (₹)" htmlFor="edit-asset-base">
                      <input
                        id="edit-asset-base"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={basePrice}
                        onChange={(event) => setBasePrice(event.target.value)}
                        autoComplete="off"
                      />
                    </Field>
                    <Field
                      label="Registration charges (₹)"
                      htmlFor="edit-asset-registration"
                      hint="Optional."
                    >
                      <input
                        id="edit-asset-registration"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={registration}
                        onChange={(event) => setRegistration(event.target.value)}
                        placeholder="e.g. 150000"
                        autoComplete="off"
                      />
                    </Field>
                    <Field label="Brokerage (₹)" htmlFor="edit-asset-brokerage" hint="Optional.">
                      <input
                        id="edit-asset-brokerage"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={brokerage}
                        onChange={(event) => setBrokerage(event.target.value)}
                        placeholder="e.g. 50000"
                        autoComplete="off"
                      />
                    </Field>
                    <Field
                      label="Area (sq.ft)"
                      htmlFor="edit-asset-area"
                      hint="Optional. Positive number, up to 6 decimals."
                    >
                      <input
                        id="edit-asset-area"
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
                      label="Current rate (₹ per sq.ft)"
                      htmlFor="edit-asset-rate"
                      hint="Needs an area. Entering or changing the rate records a dated rate entry."
                    >
                      <input
                        id="edit-asset-rate"
                        className="input fig"
                        type="text"
                        inputMode="decimal"
                        value={rate}
                        onChange={(event) => setRate(event.target.value)}
                        placeholder="e.g. 5000"
                        autoComplete="off"
                      />
                    </Field>
                  </>
                )}

                {!isBusiness && !isInvestment && (
                  <>
                    {isCash ? (
                      <Field label="Cash balance (₹)" htmlFor="edit-asset-cash">
                        <input
                          id="edit-asset-cash"
                          className="input fig"
                          type="text"
                          inputMode="decimal"
                          value={current}
                          onChange={(event) => setCurrent(event.target.value)}
                          autoComplete="off"
                        />
                      </Field>
                    ) : (
                      <>
                        {!isRealEstate && !hasMultipleMetalLots && !isDepositTerms && (
                          <Field
                            label={
                              isJewellery
                                ? 'Buy price (₹)'
                                : isMetal
                                  ? 'Purchase price (₹)'
                                  : 'Invested amount (₹)'
                            }
                            htmlFor="edit-asset-invested"
                            hint={
                              isJewellery
                                ? 'Optional total paid including making charges and GST.'
                                : isMetal
                                  ? 'What you paid for this gold or silver.'
                                  : undefined
                            }
                          >
                            <input
                              id="edit-asset-invested"
                              className="input fig"
                              type="text"
                              inputMode="decimal"
                              value={invested}
                              onChange={(event) => setInvested(event.target.value)}
                              autoComplete="off"
                            />
                          </Field>
                        )}
                        {!isMetal && !isJewellery && !isDepositTerms && (
                          <Field
                            label="Current value (₹)"
                            htmlFor="edit-asset-current"
                            hint={
                              isRealEstate && rateEntered
                                ? 'Calculated as area × current rate.'
                                : isRealEstate
                                  ? 'Enter manually, or set Area and Current rate to calculate it.'
                                  : undefined
                            }
                          >
                            <input
                              id="edit-asset-current"
                              className="input fig"
                              type="text"
                              inputMode="decimal"
                              value={
                                isRealEstate && rateEntered
                                  ? computedRateValue !== null
                                    ? paiseToRupeesInput(computedRateValue)
                                    : ''
                                  : current
                              }
                              onChange={(event) => setCurrent(event.target.value)}
                              readOnly={isRealEstate && rateEntered}
                              aria-readonly={isRealEstate && rateEntered ? true : undefined}
                              placeholder={isRealEstate && rateEntered ? 'Calculated' : undefined}
                              autoComplete="off"
                            />
                          </Field>
                        )}
                      </>
                    )}
                  </>
                )}
              </div>
            )}

            {isJewellery && (
              <p className="edit-preview" role="status">
                {metalPreviewPaise !== null && selectedRate !== null ? (
                  <>
                    <strong>Current value: {formatInr(metalPreviewPaise)}</strong> ({weightValue}{' '}
                    g × {formatRateValue(selectedRate)}/g, {jewelleryMetalLabel(metalType)}{' '}
                    {jewelleryQualityLabel(metalType, quality)}). Updates automatically with live
                    metal rates.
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
                    rates or save a manual override in Settings; this item will not count towards
                    net worth until a rate is available.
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
                    {hasMultipleMetalLots
                      ? ' Grams and invested cost come from the purchase entries on this asset’s page.'
                      : ''}
                  </>
                ) : (
                  <>Set metal rates in Settings (or refresh them) to value this holding automatically.</>
                )}
              </p>
            )}
            {isRealEstate && (
              <p className="edit-preview" role="status">
                <strong>
                  Total cost: {totalCost !== null ? formatInr(totalCost) : '—'}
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
                    <strong>
                      Current value: {formatInr(depositPreview.current_value_paise)}
                    </strong>{' '}
                    as of today ·{' '}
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
        )}

        <section className="edit-form-section" aria-labelledby="edit-asset-notes-title">
          <div className="edit-form-section-head">
            <h3 id="edit-asset-notes-title" className="serif form-subhead">
              Notes
            </h3>
            <p className="hint">Optional context you want to remember about this asset.</p>
          </div>
          <Field label="Notes" htmlFor="edit-asset-notes">
            <textarea
              id="edit-asset-notes"
              className="input textarea"
              rows={3}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Optional"
            />
          </Field>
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
    </section>
  );
}
