// Shared sorting helpers and table comparators for data tables.
// Null, undefined, empty, and unavailable values always sort last in both directions.

export type SortDirection = 'asc' | 'desc';

export interface SortState<K extends string> {
  key: K;
  direction: SortDirection;
}

export interface SortOption<K extends string> {
  value: K;
  label: string;
}

export function toggleSort<K extends string>(
  current: SortState<K>,
  key: K,
  defaultDirection: (key: K) => SortDirection,
): SortState<K> {
  if (current.key === key) {
    return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' };
  }
  return { key, direction: defaultDirection(key) };
}

export function compareText(a: string, b: string): number {
  return a.localeCompare(b, 'en', { sensitivity: 'base' });
}

export function compareNullableText(
  a: string | null | undefined,
  b: string | null | undefined,
  dir: 1 | -1,
): number {
  const aVal = (a ?? '').trim() || null;
  const bVal = (b ?? '').trim() || null;
  if (aVal === null && bVal === null) return 0;
  if (aVal === null) return 1;
  if (bVal === null) return -1;
  return compareText(aVal, bVal) * dir;
}

export function compareNullableDate(
  a: string | null | undefined,
  b: string | null | undefined,
  dir: 1 | -1,
): number {
  const aVal = (a ?? '').trim() || null;
  const bVal = (b ?? '').trim() || null;
  if (aVal === null && bVal === null) return 0;
  if (aVal === null) return 1;
  if (bVal === null) return -1;
  return aVal.localeCompare(bVal) * dir;
}

export function compareNullableNumber(
  a: number | null | undefined,
  b: number | null | undefined,
  dir: 1 | -1,
): number {
  const aValid = typeof a === 'number' && Number.isFinite(a);
  const bValid = typeof b === 'number' && Number.isFinite(b);
  if (!aValid && !bValid) return 0;
  if (!aValid) return 1;
  if (!bValid) return -1;
  return (a - b) * dir;
}

export function parsePercent(value: string | null | undefined): number | null {
  if (!value) return null;
  const cleaned = value.replace(/[%,\s]/g, '');
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) ? parsed : null;
}

/* ---------- Assets table ---------- */

export type AssetSortKey =
  | 'name'
  | 'type'
  | 'invested'
  | 'current'
  | 'gain'
  | 'xirr'
  | 'valued';

export type AssetSortState = SortState<AssetSortKey>;

export const DEFAULT_ASSET_SORT: AssetSortState = { key: 'name', direction: 'asc' };

export const ASSET_SORT_OPTIONS: readonly SortOption<AssetSortKey>[] = [
  { value: 'name', label: 'Asset' },
  { value: 'type', label: 'Type' },
  { value: 'invested', label: 'Invested' },
  { value: 'current', label: 'Current value' },
  { value: 'gain', label: 'Gain / loss' },
  { value: 'xirr', label: 'Return (XIRR)' },
  { value: 'valued', label: 'Last valued' },
];

export function defaultAssetSortDirection(key: AssetSortKey): SortDirection {
  switch (key) {
    case 'name':
    case 'type':
      return 'asc';
    case 'invested':
    case 'current':
    case 'gain':
    case 'xirr':
    case 'valued':
      return 'desc';
  }
}

export interface AssetSortInput {
  id: number;
  name: string;
  category: string;
  invested_paise: number;
  current_value_paise: number;
  current_value_available: boolean;
  xirr_pct?: string | null;
  valuation_on?: string | null;
}

function assetGainPaise(asset: AssetSortInput): number | null {
  if (!asset.current_value_available) return null;
  if (asset.category === 'jewellery' && asset.invested_paise <= 0) return null;
  return asset.current_value_paise - asset.invested_paise;
}

export function sortAssets<T extends AssetSortInput>(
  assets: readonly T[],
  sort: AssetSortState,
  categoryLabelFn: (category: string) => string,
): T[] {
  const dir: 1 | -1 = sort.direction === 'asc' ? 1 : -1;
  return [...assets].sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'name':
        cmp = compareText(a.name, b.name) * dir;
        break;
      case 'type':
        cmp = compareText(categoryLabelFn(a.category), categoryLabelFn(b.category)) * dir;
        break;
      case 'invested':
        cmp = compareNullableNumber(a.invested_paise, b.invested_paise, dir);
        break;
      case 'current':
        cmp = compareNullableNumber(
          a.current_value_available ? a.current_value_paise : null,
          b.current_value_available ? b.current_value_paise : null,
          dir,
        );
        break;
      case 'gain':
        cmp = compareNullableNumber(assetGainPaise(a), assetGainPaise(b), dir);
        break;
      case 'xirr':
        cmp = compareNullableNumber(parsePercent(a.xirr_pct), parsePercent(b.xirr_pct), dir);
        break;
      case 'valued':
        cmp = compareNullableDate(a.valuation_on, b.valuation_on, dir);
        break;
    }
    if (cmp !== 0) return cmp;
    const byName = compareText(a.name, b.name);
    if (byName !== 0) return byName;
    return a.id - b.id;
  });
}

/* ---------- Insurance table ---------- */

export type InsuranceSortKey =
  | 'name'
  | 'provider'
  | 'type'
  | 'premium'
  | 'due'
  | 'status';

export type InsuranceSortState = SortState<InsuranceSortKey>;

export const DEFAULT_INSURANCE_SORT: InsuranceSortState = { key: 'due', direction: 'asc' };

export const INSURANCE_SORT_OPTIONS: readonly SortOption<InsuranceSortKey>[] = [
  { value: 'name', label: 'Policy' },
  { value: 'provider', label: 'Provider' },
  { value: 'type', label: 'Type' },
  { value: 'premium', label: 'Premium (annual)' },
  { value: 'due', label: 'Next due' },
  { value: 'status', label: 'Status' },
];

export function defaultInsuranceSortDirection(key: InsuranceSortKey): SortDirection {
  switch (key) {
    case 'name':
    case 'provider':
    case 'type':
    case 'due':
    case 'status':
      return 'asc';
    case 'premium':
      return 'desc';
  }
}

export interface InsuranceSortInput {
  id: number;
  name: string;
  insurer?: string | null;
  category: string;
  premium_paise: number;
  frequency: string;
  next_due_on?: string | null;
  status: string;
}

export function sortInsurancePolicies<T extends InsuranceSortInput>(
  policies: readonly T[],
  sort: InsuranceSortState,
  opts: {
    annualPremium: (policy: T) => number;
    categoryLabel: (category: string) => string;
    statusLabel: (status: string) => string;
  },
): T[] {
  const dir: 1 | -1 = sort.direction === 'asc' ? 1 : -1;
  return [...policies].sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'name':
        cmp = compareText(a.name, b.name) * dir;
        break;
      case 'provider':
        cmp = compareNullableText(a.insurer, b.insurer, dir);
        break;
      case 'type':
        cmp = compareText(opts.categoryLabel(a.category), opts.categoryLabel(b.category)) * dir;
        break;
      case 'premium': {
        const aPrem = opts.annualPremium(a);
        const bPrem = opts.annualPremium(b);
        cmp = compareNullableNumber(aPrem > 0 ? aPrem : null, bPrem > 0 ? bPrem : null, dir);
        break;
      }
      case 'due':
        cmp = compareNullableDate(a.next_due_on, b.next_due_on, dir);
        break;
      case 'status':
        cmp = compareText(opts.statusLabel(a.status), opts.statusLabel(b.status)) * dir;
        break;
    }
    if (cmp !== 0) return cmp;
    const byName = compareText(a.name, b.name);
    if (byName !== 0) return byName;
    return a.id - b.id;
  });
}

/* ---------- Recurring bills table ---------- */

export type RecurringSortKey =
  | 'label'
  | 'category'
  | 'cadence'
  | 'due'
  | 'amount'
  | 'status';

export type RecurringSortState = SortState<RecurringSortKey>;

export const DEFAULT_RECURRING_SORT: RecurringSortState = { key: 'due', direction: 'asc' };

export const RECURRING_SORT_OPTIONS: readonly SortOption<RecurringSortKey>[] = [
  { value: 'label', label: 'Bill' },
  { value: 'category', label: 'Category' },
  { value: 'cadence', label: 'Cadence' },
  { value: 'due', label: 'Next due' },
  { value: 'amount', label: 'Amount' },
  { value: 'status', label: 'Status' },
];

export function defaultRecurringSortDirection(key: RecurringSortKey): SortDirection {
  switch (key) {
    case 'label':
    case 'category':
    case 'cadence':
    case 'due':
    case 'status':
      return 'asc';
    case 'amount':
      return 'desc';
  }
}

export interface RecurringSortInput {
  id: number;
  label: string;
  category_id?: number | null;
  cadence: string;
  next_due_date?: string | null;
  amount_paise: number;
  active: boolean;
}

const CADENCE_ORDER: Record<string, number> = {
  weekly: 1,
  monthly: 2,
  quarterly: 3,
  yearly: 4,
};

export function sortRecurringItems<T extends RecurringSortInput>(
  items: readonly T[],
  sort: RecurringSortState,
  categoryName: (categoryId: number | null | undefined) => string | null,
): T[] {
  const dir: 1 | -1 = sort.direction === 'asc' ? 1 : -1;
  return [...items].sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'label':
        cmp = compareText(a.label, b.label) * dir;
        break;
      case 'category':
        cmp = compareNullableText(categoryName(a.category_id), categoryName(b.category_id), dir);
        break;
      case 'cadence': {
        const rankA = CADENCE_ORDER[a.cadence] ?? 99;
        const rankB = CADENCE_ORDER[b.cadence] ?? 99;
        cmp = (rankA - rankB) * dir;
        break;
      }
      case 'due':
        cmp = compareNullableDate(a.next_due_date, b.next_due_date, dir);
        break;
      case 'amount':
        cmp = compareNullableNumber(a.amount_paise, b.amount_paise, dir);
        break;
      case 'status':
        // Active (0) before Paused (1) in ascending order.
        cmp = ((a.active ? 0 : 1) - (b.active ? 0 : 1)) * dir;
        break;
    }
    if (cmp !== 0) return cmp;
    const byLabel = compareText(a.label, b.label);
    if (byLabel !== 0) return byLabel;
    return a.id - b.id;
  });
}

/* ---------- History snapshots table ---------- */

export type SnapshotSortKey =
  | 'month'
  | 'assets'
  | 'liabilities'
  | 'net_worth'
  | 'source';

export type SnapshotSortState = SortState<SnapshotSortKey>;

export const DEFAULT_SNAPSHOT_SORT: SnapshotSortState = { key: 'month', direction: 'desc' };

export const SNAPSHOT_SORT_OPTIONS: readonly SortOption<SnapshotSortKey>[] = [
  { value: 'month', label: 'Month' },
  { value: 'assets', label: 'Assets' },
  { value: 'liabilities', label: 'Liabilities' },
  { value: 'net_worth', label: 'Net worth' },
  { value: 'source', label: 'Source' },
];

export function defaultSnapshotSortDirection(key: SnapshotSortKey): SortDirection {
  switch (key) {
    case 'source':
      return 'asc';
    case 'month':
    case 'assets':
    case 'liabilities':
    case 'net_worth':
      return 'desc';
  }
}

export interface SnapshotSortInput {
  id: number;
  month: string;
  assets_paise: number;
  liabilities_paise: number;
  net_worth_paise: number;
  source: string;
}

export function sortSnapshots<T extends SnapshotSortInput>(
  snapshots: readonly T[],
  sort: SnapshotSortState,
  sourceLabelFn: (source: string) => string,
): T[] {
  const dir: 1 | -1 = sort.direction === 'asc' ? 1 : -1;
  return [...snapshots].sort((a, b) => {
    let cmp = 0;
    switch (sort.key) {
      case 'month':
        cmp = compareNullableDate(a.month, b.month, dir);
        break;
      case 'assets':
        cmp = compareNullableNumber(a.assets_paise, b.assets_paise, dir);
        break;
      case 'liabilities':
        cmp = compareNullableNumber(a.liabilities_paise, b.liabilities_paise, dir);
        break;
      case 'net_worth':
        cmp = compareNullableNumber(a.net_worth_paise, b.net_worth_paise, dir);
        break;
      case 'source':
        cmp = compareText(sourceLabelFn(a.source), sourceLabelFn(b.source)) * dir;
        break;
    }
    if (cmp !== 0) return cmp;
    const byMonth = b.month.localeCompare(a.month);
    if (byMonth !== 0) return byMonth;
    return b.id - a.id;
  });
}
