import type { AssetCategory, LoanType, PolicyCategory, PremiumFrequency } from './api';

export const ASSET_CATEGORIES: { value: AssetCategory; label: string }[] = [
  { value: 'business', label: 'Business' },
  { value: 'real_estate', label: 'Real estate' },
  { value: 'stocks', label: 'Stocks' },
  { value: 'mutual_funds', label: 'Mutual funds' },
  { value: 'nps', label: 'NPS' },
  { value: 'epf', label: 'EPF' },
  { value: 'fd', label: 'FD' },
  { value: 'rd', label: 'RD' },
  { value: 'gold', label: 'Gold' },
  { value: 'silver', label: 'Silver' },
  { value: 'jewellery', label: 'Jewellery' },
  { value: 'bank', label: 'Bank' },
  { value: 'cash', label: 'Cash' },
  { value: 'other', label: 'Other' },
];

/** Asset categories whose value and invested amount come from the investment ledger. */
export const INVESTMENT_LEDGER_CATEGORIES = ['nps', 'epf', 'stocks', 'mutual_funds'];

/** High-level classes used by allocation charts and as a per-asset override. */
export type AssetClass =
  | 'business'
  | 'equity'
  | 'real_estate'
  | 'debt'
  | 'gold'
  | 'jewellery'
  | 'cash'
  | 'other';

export const ASSET_CLASSES: { value: AssetClass; label: string }[] = [
  { value: 'business', label: 'Business' },
  { value: 'equity', label: 'Equity' },
  { value: 'real_estate', label: 'Real Estate' },
  { value: 'debt', label: 'Debt' },
  { value: 'gold', label: 'Silver / Gold Coins' },
  { value: 'jewellery', label: 'Jewellery' },
  { value: 'cash', label: 'Cash' },
  { value: 'other', label: 'Other' },
];

const ASSET_CLASS_LABELS: Record<string, string> = Object.fromEntries(
  ASSET_CLASSES.map((item) => [item.value, item.label]),
);

export function isAssetClass(value: string | null | undefined): value is AssetClass {
  return Boolean(value && Object.hasOwn(ASSET_CLASS_LABELS, value));
}

export function defaultAssetClass(category: string): AssetClass {
  if (category === 'business') return 'business';
  if (category === 'real_estate') return 'real_estate';
  if (category === 'stocks' || category === 'mutual_funds') return 'equity';
  if (['nps', 'epf', 'fd', 'rd'].includes(category)) return 'debt';
  if (category === 'gold' || category === 'silver') return 'gold';
  if (category === 'jewellery') return 'jewellery';
  if (category === 'bank' || category === 'cash') return 'cash';
  return 'other';
}

/** High-level asset class: explicit `details.asset_class` override, otherwise from category. */
export function assetClass(asset: {
  category: string;
  details?: Record<string, unknown> | null;
}): AssetClass {
  const override = asset.details?.asset_class;
  return isAssetClass(typeof override === 'string' ? override : null)
    ? (override as AssetClass)
    : defaultAssetClass(asset.category);
}

export function assetClassLabel(value: string): string {
  return lookupLabel(ASSET_CLASS_LABELS, value) ?? titleCase(value.replace(/_/g, ' '));
}

/** Broad groups used by the Assets filter pills. */
export type AssetGroup =
  | 'all'
  | 'real_estate'
  | 'business'
  | 'equity'
  | 'debt'
  | 'coins'
  | 'jewellery'
  | 'other';

export const ASSET_GROUPS: { value: AssetGroup; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'real_estate', label: 'Real Estate' },
  { value: 'business', label: 'Business' },
  { value: 'equity', label: 'Equity' },
  { value: 'debt', label: 'Debt' },
  { value: 'coins', label: 'Silver / Gold Coins' },
  { value: 'jewellery', label: 'Jewellery' },
  { value: 'other', label: 'Other' },
];

export function assetGroup(category: string): Exclude<AssetGroup, 'all'> {
  if (category === 'real_estate') return 'real_estate';
  if (category === 'business') return 'business';
  if (category === 'stocks' || category === 'mutual_funds') return 'equity';
  if (['nps', 'epf', 'fd', 'rd'].includes(category)) return 'debt';
  if (category === 'gold' || category === 'silver') return 'coins';
  if (category === 'jewellery') return 'jewellery';
  return 'other';
}

export function assetGroupForClass(value: AssetClass): Exclude<AssetGroup, 'all'> {
  if (
    value === 'real_estate' ||
    value === 'business' ||
    value === 'equity' ||
    value === 'debt'
  ) {
    return value;
  }
  if (value === 'gold') return 'coins';
  if (value === 'jewellery') return 'jewellery';
  return 'other';
}


/** Default asset category when adding a new asset from a filtered Assets group. */
export function defaultCategoryForGroup(group: AssetGroup): AssetCategory {
  if (group === 'business') return 'business';
  if (group === 'equity') return 'stocks';
  if (group === 'debt') return 'fd';
  if (group === 'coins') return 'gold';
  if (group === 'jewellery') return 'jewellery';
  if (group === 'other') return 'other';
  return 'real_estate';
}

export function isAssetGroup(value: string | null): value is AssetGroup {
  return ASSET_GROUPS.some((group) => group.value === value);
}

/** Filter-pill label for the Assets group that a high-level class maps to. */
export function assetGroupLabelForClass(value: AssetClass): string {
  const group = assetGroupForClass(value);
  return ASSET_GROUPS.find((item) => item.value === group)?.label ?? 'Other';
}

export function isInvestmentLedgerCategory(category: string): boolean {
  return INVESTMENT_LEDGER_CATEGORIES.includes(category);
}

const ASSET_CATEGORY_LABELS: Record<string, string> = Object.fromEntries(
  ASSET_CATEGORIES.map((c) => [c.value, c.label]),
);

export function categoryLabel(category: string): string {
  return lookupLabel(ASSET_CATEGORY_LABELS, category) ?? titleCase(category.replace(/_/g, ' '));
}

export const LOAN_TYPES: { value: LoanType; label: string }[] = [
  { value: 'personal', label: 'Personal' },
  { value: 'shop', label: 'Shop' },
  { value: 'gold', label: 'Gold' },
  { value: 'other', label: 'Other' },
];

export const GOLD_PURITY_OPTIONS: { value: string; label: string }[] = [
  { value: '999', label: '999 · 24K' },
  { value: '916', label: '916 · 22K' },
  { value: '750', label: '750 · 18K' },
];

export const SILVER_PURITY_OPTIONS: { value: string; label: string }[] = [
  { value: '999', label: '999 · fine silver' },
  { value: '925', label: '925 · sterling silver' },
  { value: '800', label: '800 · 80 touch silver' },
];

export const PLATINUM_PURITY_OPTIONS: { value: string; label: string }[] = [
  { value: '999', label: '999 · fine platinum' },
  { value: '950', label: '950 · platinum' },
  { value: '900', label: '900 · platinum' },
];

export function purityOptions(category: string): { value: string; label: string }[] {
  if (category === 'silver') return SILVER_PURITY_OPTIONS;
  if (category === 'platinum') return PLATINUM_PURITY_OPTIONS;
  return GOLD_PURITY_OPTIONS;
}

export const JEWELLERY_METAL_TYPES: { value: string; label: string }[] = [
  { value: 'gold', label: 'Gold' },
  { value: 'silver', label: 'Silver' },
  { value: 'platinum', label: 'Platinum' },
];

export const JEWELLERY_QUALITIES: Record<string, { value: string; label: string }[]> = {
  gold: [
    { value: '22K', label: '22K' },
    { value: '24K', label: '24K' },
    { value: '18K', label: '18K' },
  ],
  silver: [
    { value: '999', label: '999' },
    { value: '925', label: '925' },
    { value: '800', label: '800 (80 touch)' },
  ],
  platinum: [
    { value: '950', label: '950' },
    { value: '999', label: '999' },
    { value: '900', label: '900' },
  ],
};

export const JEWELLERY_DEFAULT_QUALITY: Record<string, string> = {
  gold: '22K',
  silver: '999',
  platinum: '950',
};

export function jewelleryQualities(metal: string): { value: string; label: string }[] {
  return JEWELLERY_QUALITIES[metal] ?? JEWELLERY_QUALITIES.gold;
}

export function jewelleryMetalLabel(metal: string): string {
  return JEWELLERY_METAL_TYPES.find((item) => item.value === metal)?.label ?? titleCase(metal);
}

export function jewelleryQualityLabel(metal: string, quality: string): string {
  const match = jewelleryQualities(metal).find((item) => item.value === quality);
  return match ? match.label : quality;
}

/** Purity key understood by metalRateForPurity for a jewellery metal + quality. */
export function jewelleryPurity(metal: string, quality: string): string | null {
  if (metal === 'gold') {
    if (quality === '24K') return '999';
    if (quality === '22K') return '916';
    if (quality === '18K') return '750';
    return null;
  }
  if (metal === 'silver' || metal === 'platinum') {
    return jewelleryQualities(metal).some((item) => item.value === quality) ? quality : null;
  }
  return null;
}

export function purityLabel(category: string, purity: string): string {
  const match = purityOptions(category).find((option) => option.value === purity);
  return match ? match.label : purity;
}

const LOAN_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  LOAN_TYPES.map((t) => [t.value, t.label]),
);

export function loanTypeLabel(type: string): string {
  return lookupLabel(LOAN_TYPE_LABELS, type) ?? titleCase(type.replace(/_/g, ' '));
}

export const POLICY_CATEGORIES: { value: PolicyCategory; label: string }[] = [
  { value: 'life', label: 'Life' },
  { value: 'health', label: 'Health' },
  { value: 'vehicle', label: 'Vehicle' },
  { value: 'other', label: 'Other' },
];

const POLICY_CATEGORY_LABELS: Record<string, string> = {
  ...Object.fromEntries(POLICY_CATEGORIES.map((c) => [c.value, c.label])),
  term_life: 'Term life',
};

export function policyCategoryLabel(category: string): string {
  return lookupLabel(POLICY_CATEGORY_LABELS, category) ?? titleCase(category.replace(/_/g, ' '));
}

export const PREMIUM_FREQUENCIES: { value: PremiumFrequency; label: string }[] = [
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'half_yearly', label: 'Half-yearly' },
  { value: 'annual', label: 'Annual' },
  { value: 'biennial', label: 'Every 2 years' },
  { value: 'triennial', label: 'Every 3 years' },
];

const FREQUENCY_LABELS: Record<string, string> = {
  ...Object.fromEntries(PREMIUM_FREQUENCIES.map((f) => [f.value, f.label])),
  yearly: 'Annual',
  semi_annual: 'Half-yearly',
};

export function frequencyLabel(frequency: string): string {
  return lookupLabel(FREQUENCY_LABELS, frequency) ?? titleCase(frequency.replace(/_/g, ' '));
}

const STATUS_LABELS: Record<string, string> = {
  active: 'Active',
  sold: 'Sold',
  archived: 'Archived',
  closed: 'Closed',
  lapsed: 'Lapsed',
  matured: 'Matured',
};

export function statusLabel(status: string): string {
  return lookupLabel(STATUS_LABELS, status) ?? titleCase(status.replace(/_/g, ' '));
}

const SOURCE_LABELS: Record<string, string> = {
  manual: 'Manual',
  auto: 'Automatic',
  automatic: 'Automatic',
  import: 'Imported',
  imported: 'Imported',
};

export function sourceLabel(source: string): string {
  return lookupLabel(SOURCE_LABELS, source) ?? titleCase(source.replace(/_/g, ' '));
}

const ROLE_LABELS: Record<string, string> = {
  owner: 'Household admin',
  member: 'Standard member',
  admin: 'Admin',
  viewer: 'Viewer',
};

export function roleLabel(role: string | undefined): string {
  if (!role) return '—';
  return lookupLabel(ROLE_LABELS, role) ?? titleCase(role.replace(/_/g, ' '));
}

function lookupLabel(labels: Record<string, string>, key: string): string | undefined {
  return Object.hasOwn(labels, key) ? labels[key] : undefined;
}

function titleCase(value: string): string {
  if (!value) return value;
  return value.charAt(0).toUpperCase() + value.slice(1);
}
