import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_ASSET_SORT,
  DEFAULT_INSURANCE_SORT,
  DEFAULT_RECURRING_SORT,
  DEFAULT_SNAPSHOT_SORT,
  compareNullableDate,
  compareNullableNumber,
  compareNullableText,
  defaultAssetSortDirection,
  defaultInsuranceSortDirection,
  defaultRecurringSortDirection,
  defaultSnapshotSortDirection,
  parsePercent,
  sortAssets,
  sortInsurancePolicies,
  sortRecurringItems,
  sortSnapshots,
  toggleSort,
} from '../src/sorting.ts';

test('toggleSort flips active column direction and uses default for new column', () => {
  assert.deepEqual(
    toggleSort(DEFAULT_ASSET_SORT, 'name', defaultAssetSortDirection),
    { key: 'name', direction: 'desc' },
  );
  assert.deepEqual(
    toggleSort(DEFAULT_ASSET_SORT, 'current', defaultAssetSortDirection),
    { key: 'current', direction: 'desc' },
  );
  assert.deepEqual(
    toggleSort({ key: 'current', direction: 'desc' }, 'type', defaultAssetSortDirection),
    { key: 'type', direction: 'asc' },
  );
});

test('nullable comparators always keep nulls last in both directions', () => {
  assert.equal(compareNullableDate(null, '2026-01-01', 1), 1);
  assert.equal(compareNullableDate(null, '2026-01-01', -1), 1);
  assert.equal(compareNullableDate('2026-01-01', null, 1), -1);
  assert.equal(compareNullableDate('2026-01-01', null, -1), -1);

  assert.equal(compareNullableNumber(null, 100, 1), 1);
  assert.equal(compareNullableNumber(null, 100, -1), 1);
  assert.equal(compareNullableNumber(NaN, 100, -1), 1);

  assert.equal(compareNullableText('', 'HDFC', 1), 1);
  assert.equal(compareNullableText('', 'HDFC', -1), 1);
});

test('parsePercent handles formatted percentages and blanks', () => {
  assert.equal(parsePercent('12.5%'), 12.5);
  assert.equal(parsePercent('-4.2%'), -4.2);
  assert.equal(parsePercent('1,234.5%'), 1234.5);
  assert.equal(parsePercent(null), null);
  assert.equal(parsePercent(''), null);
  assert.equal(parsePercent('—'), null);
});

test('sortAssets sorts names, amounts, XIRR, and keeps unavailable/null values last', () => {
  const assets = [
    {
      id: 1,
      name: 'Gold Coin',
      category: 'gold',
      invested_paise: 50000,
      current_value_paise: 0,
      current_value_available: false,
      xirr_pct: null,
      valuation_on: null,
    },
    {
      id: 2,
      name: 'Beta MF',
      category: 'mf',
      invested_paise: 100000,
      current_value_paise: 140000,
      current_value_available: true,
      xirr_pct: '15.2%',
      valuation_on: '2026-02-01',
    },
    {
      id: 3,
      name: 'Alpha FD',
      category: 'fd',
      invested_paise: 200000,
      current_value_paise: 210000,
      current_value_available: true,
      xirr_pct: '-1.5%',
      valuation_on: '2026-03-01',
    },
  ];
  const label = (c) => c;

  assert.deepEqual(
    sortAssets(assets, DEFAULT_ASSET_SORT, label).map((a) => a.name),
    ['Alpha FD', 'Beta MF', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'current', direction: 'asc' }, label).map((a) => a.name),
    ['Beta MF', 'Alpha FD', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'current', direction: 'desc' }, label).map((a) => a.name),
    ['Alpha FD', 'Beta MF', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'gain', direction: 'desc' }, label).map((a) => a.name),
    ['Beta MF', 'Alpha FD', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'xirr', direction: 'desc' }, label).map((a) => a.name),
    ['Beta MF', 'Alpha FD', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'valued', direction: 'asc' }, label).map((a) => a.name),
    ['Beta MF', 'Alpha FD', 'Gold Coin'],
  );
  assert.deepEqual(
    sortAssets(assets, { key: 'valued', direction: 'desc' }, label).map((a) => a.name),
    ['Alpha FD', 'Beta MF', 'Gold Coin'],
  );
});

test('sortInsurancePolicies keeps missing provider, premium, and next due dates last', () => {
  const policies = [
    {
      id: 1,
      name: 'No Dates Policy',
      insurer: '',
      category: 'health',
      premium_paise: 0,
      frequency: 'annual',
      next_due_on: null,
      status: 'inactive',
    },
    {
      id: 2,
      name: 'Term Life',
      insurer: 'HDFC Life',
      category: 'life',
      premium_paise: 120000,
      frequency: 'annual',
      next_due_on: '2026-08-15',
      status: 'active',
    },
    {
      id: 3,
      name: 'Family Health',
      insurer: 'Acko',
      category: 'health',
      premium_paise: 240000,
      frequency: 'annual',
      next_due_on: '2026-05-01',
      status: 'active',
    },
  ];
  const opts = {
    annualPremium: (p) => p.premium_paise,
    categoryLabel: (c) => c,
    statusLabel: (s) => s,
  };

  assert.deepEqual(
    sortInsurancePolicies(policies, DEFAULT_INSURANCE_SORT, opts).map((p) => p.name),
    ['Family Health', 'Term Life', 'No Dates Policy'],
  );
  assert.deepEqual(
    sortInsurancePolicies(policies, { key: 'due', direction: 'desc' }, opts).map((p) => p.name),
    ['Term Life', 'Family Health', 'No Dates Policy'],
  );
  assert.deepEqual(
    sortInsurancePolicies(policies, { key: 'provider', direction: 'asc' }, opts).map((p) => p.name),
    ['Family Health', 'Term Life', 'No Dates Policy'],
  );
  assert.deepEqual(
    sortInsurancePolicies(policies, { key: 'premium', direction: 'desc' }, opts).map((p) => p.name),
    ['Family Health', 'Term Life', 'No Dates Policy'],
  );
  assert.equal(defaultInsuranceSortDirection('premium'), 'desc');
  assert.equal(defaultInsuranceSortDirection('due'), 'asc');
});

test('sortRecurringItems sorts by cadence rank, category nulls last, status active first', () => {
  const items = [
    {
      id: 1,
      label: 'Internet',
      category_id: null,
      cadence: 'monthly',
      next_due_date: '2026-05-10',
      amount_paise: 99900,
      active: false,
    },
    {
      id: 2,
      label: 'Insurance Renewal',
      category_id: 2,
      cadence: 'yearly',
      next_due_date: '2026-12-01',
      amount_paise: 1500000,
      active: true,
    },
    {
      id: 3,
      label: 'Milk',
      category_id: 1,
      cadence: 'weekly',
      next_due_date: '2026-05-03',
      amount_paise: 50000,
      active: true,
    },
  ];
  const categoryName = (id) => (id === 1 ? 'Groceries' : id === 2 ? 'Bills' : null);

  assert.deepEqual(
    sortRecurringItems(items, DEFAULT_RECURRING_SORT, categoryName).map((i) => i.label),
    ['Milk', 'Internet', 'Insurance Renewal'],
  );
  assert.deepEqual(
    sortRecurringItems(items, { key: 'category', direction: 'asc' }, categoryName).map((i) => i.label),
    ['Insurance Renewal', 'Milk', 'Internet'],
  );
  assert.deepEqual(
    sortRecurringItems(items, { key: 'cadence', direction: 'asc' }, categoryName).map((i) => i.label),
    ['Milk', 'Internet', 'Insurance Renewal'],
  );
  assert.deepEqual(
    sortRecurringItems(items, { key: 'amount', direction: 'desc' }, categoryName).map((i) => i.label),
    ['Insurance Renewal', 'Internet', 'Milk'],
  );
  assert.deepEqual(
    sortRecurringItems(items, { key: 'status', direction: 'asc' }, categoryName).map((i) => i.label),
    ['Insurance Renewal', 'Milk', 'Internet'],
  );
  assert.equal(defaultRecurringSortDirection('amount'), 'desc');
});

test('sortSnapshots defaults to newest month first and sorts numeric columns descending', () => {
  const snapshots = [
    { id: 1, month: '2026-01', assets_paise: 100, liabilities_paise: 50, net_worth_paise: 50, source: 'auto' },
    { id: 2, month: '2026-03', assets_paise: 300, liabilities_paise: 20, net_worth_paise: 280, source: 'manual' },
    { id: 3, month: '2026-02', assets_paise: 200, liabilities_paise: 80, net_worth_paise: 120, source: 'auto' },
  ];
  const sourceLabel = (s) => (s === 'auto' ? 'Auto-saved' : 'Manual');

  assert.deepEqual(
    sortSnapshots(snapshots, DEFAULT_SNAPSHOT_SORT, sourceLabel).map((s) => s.month),
    ['2026-03', '2026-02', '2026-01'],
  );
  assert.deepEqual(
    sortSnapshots(snapshots, { key: 'liabilities', direction: 'desc' }, sourceLabel).map((s) => s.month),
    ['2026-02', '2026-01', '2026-03'],
  );
  assert.deepEqual(
    sortSnapshots(snapshots, { key: 'source', direction: 'asc' }, sourceLabel).map((s) => s.month),
    ['2026-02', '2026-01', '2026-03'],
  );
  assert.equal(defaultSnapshotSortDirection('month'), 'desc');
  assert.equal(defaultSnapshotSortDirection('net_worth'), 'desc');
});
