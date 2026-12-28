import type { Asset, AssetStatusFilter, AssetXirr } from './api';
import { formatInrSummary } from './format.ts';
import {
  ASSET_GROUPS,
  type AssetGroup,
  assetClass,
  assetClassLabel,
  assetGroupForClass,
  categoryLabel,
  statusLabel,
} from './labels.ts';

export interface AssetFilter {
  group: AssetGroup;
  search: string;
}

/** Client-side Assets list search: name, type, class, owner names and status labels. */
export function matchesAssetSearch(asset: Asset, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const ownerNames = Object.keys(asset.owner_allocations ?? {}).join(' ');
  return [
    asset.name,
    categoryLabel(asset.category),
    assetClassLabel(assetClass(asset)),
    ownerNames,
    statusLabel(asset.status),
  ]
    .join(' ')
    .toLowerCase()
    .includes(q);
}

/** Apply the Assets group pill and search box to the status/owner-scoped list. */
export function filterAssets(assets: Asset[], filter: AssetFilter): Asset[] {
  return assets.filter((asset) => {
    if (filter.group !== 'all' && assetGroupForClass(assetClass(asset)) !== filter.group) {
      return false;
    }
    return matchesAssetSearch(asset, filter.search);
  });
}

export interface AssetSummary {
  count: number;
  totalValuePaise: number;
  totalInvestedPaise: number;
  gainLossPaise: number;
  availableCount: number;
  unavailableCount: number;
  gainEligibleCount: number;
  unknownCostCount: number;
}

/**
 * Totals for the summary cards. Unavailable live-priced assets keep their row state but are
 * excluded from value, invested and gain/loss. Available jewellery without a buy price still
 * contributes its live value to Total assets (and 0 to Total invested), but is excluded from
 * gain/loss just like the Assets table/detail row shows `—` instead of a misleading 100% gain.
 */
export function summarizeAssets(assets: Asset[]): AssetSummary {
  let totalValuePaise = 0;
  let totalInvestedPaise = 0;
  let gainLossPaise = 0;
  let availableCount = 0;
  let unavailableCount = 0;
  let gainEligibleCount = 0;
  let unknownCostCount = 0;
  for (const asset of assets) {
    if (!asset.current_value_available) {
      unavailableCount += 1;
      continue;
    }
    availableCount += 1;
    totalValuePaise += asset.current_value_paise;
    totalInvestedPaise += asset.invested_paise;
    if (asset.category === 'jewellery' && asset.invested_paise <= 0) {
      unknownCostCount += 1;
      continue;
    }
    gainEligibleCount += 1;
    gainLossPaise += asset.current_value_paise - asset.invested_paise;
  }
  return {
    count: assets.length,
    totalValuePaise,
    totalInvestedPaise,
    gainLossPaise,
    availableCount,
    unavailableCount,
    gainEligibleCount,
    unknownCostCount,
  };
}

export interface GainLossCardView {
  label: string;
  value: string;
  valueClass: 'gain' | 'loss' | 'flat' | 'muted';
  tone: 'green' | 'red' | 'neutral';
  hint: string;
  hintTone: 'muted';
}

/** Signed total gain/loss card (never a percentage). Non-active views show — with a hint. */
export function gainLossCard(assets: Asset[], status: AssetStatusFilter): GainLossCardView {
  const label = 'Total gain / loss';
  if (status !== 'active') {
    return {
      label,
      value: '—',
      valueClass: 'muted',
      tone: 'neutral',
      hint: 'Shown for active assets only',
      hintTone: 'muted',
    };
  }
  const summary = summarizeAssets(assets);
  if (summary.count === 0) {
    return {
      label,
      value: '—',
      valueClass: 'muted',
      tone: 'neutral',
      hint: 'No matching assets',
      hintTone: 'muted',
    };
  }
  if (summary.availableCount === 0) {
    return {
      label,
      value: '—',
      valueClass: 'muted',
      tone: 'neutral',
      hint: 'Value unavailable for matching assets',
      hintTone: 'muted',
    };
  }
  const exclusions: string[] = [];
  if (summary.unavailableCount > 0) {
    exclusions.push(
      `${summary.unavailableCount} unavailable ${summary.unavailableCount === 1 ? 'asset' : 'assets'}`,
    );
  }
  if (summary.unknownCostCount > 0) {
    exclusions.push(`${summary.unknownCostCount} without a buy price`);
  }
  const hint =
    exclusions.length > 0 ? `Excludes ${exclusions.join(' · ')}` : 'Current value − invested';
  if (summary.gainEligibleCount === 0) {
    return { label, value: '—', valueClass: 'muted', tone: 'neutral', hint, hintTone: 'muted' };
  }
  const gain = summary.gainLossPaise;
  const roundedRupees = Math.floor((Math.abs(gain) + 50) / 100);
  const positive = gain > 0 && roundedRupees > 0;
  const negative = gain < 0 && roundedRupees > 0;
  const value = positive
    ? `+${formatInrSummary(gain)}`
    : negative
      ? `−${formatInrSummary(Math.abs(gain))}`
      : formatInrSummary(0);
  const valueClass = positive ? 'gain' : negative ? 'loss' : 'flat';
  const tone = positive ? 'green' : negative ? 'red' : 'neutral';
  return { label, value, valueClass, tone, hint, hintTone: 'muted' };
}

/** Dynamic XIRR card label: Portfolio XIRR for the whole active view, group label otherwise. */
export function xirrCardLabel(group: AssetGroup, search: string): string {
  if (group === 'all') return search.trim() ? 'Filtered XIRR' : 'Portfolio XIRR';
  const label = ASSET_GROUPS.find((item) => item.value === group)?.label ?? 'Other';
  return `${label} XIRR`;
}

export interface XirrCardInput {
  status: AssetStatusFilter;
  group: AssetGroup;
  search: string;
  loading: boolean;
  error: string | null;
  data: AssetXirr | null;
}

export interface XirrCardView {
  label: string;
  value: string;
  valueClass: 'gain' | 'loss' | 'muted';
  tone: 'green' | 'red' | 'neutral';
  hint: string;
  hintTone: 'muted';
  note: string | null;
}

function scopeDescription(group: AssetGroup, search: string): string {
  const trimmed = search.trim();
  const label = ASSET_GROUPS.find((item) => item.value === group)?.label ?? 'Other';
  if (group === 'all') return trimmed ? 'matching active assets' : 'active assets';
  return trimmed ? `matching ${label} assets` : `${label} assets`;
}

/**
 * XIRR card value/tone/hint and the explanatory note for the current Assets filter scope.
 * Loading or error clears the value to — (never leaves a stale filtered XIRR) and non-active
 * statuses explicitly show that XIRR is available for active assets only.
 */
export function xirrCardView(input: XirrCardInput): XirrCardView {
  const { status, group, search, loading, error, data } = input;
  const label = xirrCardLabel(group, search);
  const base = {
    label,
    value: '—',
    valueClass: 'muted' as const,
    tone: 'neutral' as const,
    hintTone: 'muted' as const,
  };
  if (status !== 'active') {
    return {
      ...base,
      hint: 'XIRR is shown for active assets only',
      note:
        'XIRR is shown for active assets only. Select Active to see an annualised return for matching active assets.',
    };
  }
  if (loading) return { ...base, hint: 'Updating XIRR…', note: null };
  if (error) return { ...base, hint: 'Could not load XIRR', note: null };
  if (!data) return { ...base, hint: 'Loading XIRR…', note: null };

  const assetCount = data.asset_count;
  const covered = data.xirr_asset_count;
  const assetWord = assetCount === 1 ? 'asset' : 'assets';
  const scope = scopeDescription(group, search);
  if (data.xirr_pct) {
    const negative = data.xirr_pct.startsWith('-');
    const suffix =
      covered < assetCount
        ? ' Add a purchase date, opening date or contribution history to include the rest.'
        : '';
    const scopePhrase = scope === 'active assets' ? '' : ` for ${scope}`;
    return {
      ...base,
      value: data.xirr_pct,
      valueClass: negative ? 'loss' : 'gain',
      tone: negative ? 'red' : 'green',
      hint: `Weighted across ${covered} of ${assetCount} ${assetWord}`,
      note: `${label} is money-weighted from combined dated cash flows${scopePhrase} — not a simple average of each asset’s XIRR — across ${covered} of ${assetCount} ${scope}.${suffix}`,
    };
  }

  if (assetCount === 0) {
    return { ...base, hint: 'No matching assets', note: null };
  }
  const hint =
    covered > 0 ? 'Not enough dated history yet' : 'Add purchase dates or contribution history';
  const suffix =
    covered > 0
      ? ' At least 30 days of dated history is needed before XIRR is shown.'
      : ' Add a purchase date, opening date or contribution history to include assets.';
  const scopePhrase = scope === 'active assets' ? '' : ` for ${scope}`;
  return {
    ...base,
    hint,
    note: `${label} is money-weighted from combined dated cash flows${scopePhrase} — not a simple average of each asset’s XIRR — across ${covered} of ${assetCount} ${scope}.${suffix}`,
  };
}
