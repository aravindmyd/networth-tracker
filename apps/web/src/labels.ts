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
  | 'cash'
  | 'other';

export const ASSET_CLASSES: { value: AssetClass; label: string }[] = [
  { value: 'business', label: 'Business' },
  { value: 'equity', label: 'Equity' },
  { value: 'real_estate', label: 'Real Estate' },
  { value: 'debt', label: 'Debt' },
  { value: 'gold', label: 'Gold & Silver' },
  { value: 'cash', label: 'Cash' },
  { value: 'other', label: 'Other' },
];

const ASSET_CLASS_LABELS: Record<string, string> = Object.fromEntries(
  ASSET_CLASSES.map((item) => [item.value, item.label]),
);

export function isAssetClass(value: string | null | undefined): value is AssetClass {
  return Boolean(value && value in ASSET_CLASS_LABELS);
}

export function defaultAssetClass(category: string): AssetClass {
  if (category === 'business') return 'business';
  if (category === 'real_estate') return 'real_estate';
  if (category === 'stocks' || category === 'mutual_funds') return 'equity';
  if (['nps', 'epf', 'fd', 'rd'].includes(category)) return 'debt';
  if (category === 'gold' || category === 'silver') return 'gold';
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
  return ASSET_CLASS_LABELS[value] ?? titleCase(value.replace(/_/g, ' '));
}

/** Broad groups used by the Assets filter pills. */
export type AssetGroup = 'all' | 'real_estate' | 'business' | 'equity' | 'debt' | 'other';

export const ASSET_GROUPS: { value: AssetGroup; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'real_estate', label: 'Real Estate' },
  { value: 'business', label: 'Business' },
  { value: 'equity', label: 'Equity' },
  { value: 'debt', label: 'Debt' },
  { value: 'other', label: 'Other' },
];

export function assetGroup(category: string): Exclude<AssetGroup, 'all'> {
  if (category === 'real_estate') return 'real_estate';
  if (category === 'business') return 'business';
  if (category === 'stocks' || category === 'mutual_funds') return 'equity';
  if (['nps', 'epf', 'fd', 'rd'].includes(category)) return 'debt';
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
  return 'other';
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
  return ASSET_CATEGORY_LABELS[category] ?? titleCase(category.replace(/_/g, ' '));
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
];

export function purityOptions(category: string): { value: string; label: string }[] {
  return category === 'silver' ? SILVER_PURITY_OPTIONS : GOLD_PURITY_OPTIONS;
}

export function purityLabel(category: string, purity: string): string {
  const match = purityOptions(category).find((option) => option.value === purity);
  return match ? match.label : purity;
}

const LOAN_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  LOAN_TYPES.map((t) => [t.value, t.label]),
);

export function loanTypeLabel(type: string): string {
  return LOAN_TYPE_LABELS[type] ?? titleCase(type);
}

export const POLICY_CATEGORIES: { value: PolicyCategory; label: string }[] = [
  { value: 'life', label: 'Life' },
  { value: 'health', label: 'Health' },
  { value: 'vehicle', label: 'Vehicle' },
  { value: 'other', label: 'Other' },
];

const POLICY_CATEGORY_LABELS: Record<string, string> = Object.fromEntries(
  POLICY_CATEGORIES.map((c) => [c.value, c.label]),
);

export function policyCategoryLabel(category: string): string {
  return POLICY_CATEGORY_LABELS[category] ?? titleCase(category);
}

export const PREMIUM_FREQUENCIES: { value: PremiumFrequency; label: string }[] = [
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'half_yearly', label: 'Half-yearly' },
  { value: 'annual', label: 'Annual' },
];

const FREQUENCY_LABELS: Record<string, string> = {
  ...Object.fromEntries(PREMIUM_FREQUENCIES.map((f) => [f.value, f.label])),
  yearly: 'Annual',
  semi_annual: 'Half-yearly',
};

export function frequencyLabel(frequency: string): string {
  return FREQUENCY_LABELS[frequency] ?? titleCase(frequency.replace(/_/g, ' '));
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
  return STATUS_LABELS[status] ?? titleCase(status.replace(/_/g, ' '));
}

const SOURCE_LABELS: Record<string, string> = {
  manual: 'Manual',
  auto: 'Automatic',
  automatic: 'Automatic',
  import: 'Imported',
  imported: 'Imported',
};

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? titleCase(source);
}

const ROLE_LABELS: Record<string, string> = {
  owner: 'Owner',
  member: 'Member',
  admin: 'Admin',
  viewer: 'Viewer',
};

export function roleLabel(role: string | undefined): string {
  if (!role) return '—';
  return ROLE_LABELS[role] ?? titleCase(role);
}

function titleCase(value: string): string {
  if (!value) return value;
  return value.charAt(0).toUpperCase() + value.slice(1);
}
