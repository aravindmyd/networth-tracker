import test from 'node:test';
import assert from 'node:assert/strict';
import {
  filterAssets,
  gainLossCard,
  matchesAssetSearch,
  summarizeAssets,
  xirrCardLabel,
  xirrCardView,
} from '../src/assetSummary.ts';

function asset(overrides = {}) {
  return {
    id: 1,
    category: 'stocks',
    name: 'Index fund',
    owner_allocations: { Asha: 100 },
    acquired_on: '2021-01-01',
    invested_paise: 1_000_000,
    current_value_paise: 1_500_000,
    monthly_investment_paise: 0,
    status: 'active',
    valuation_on: '2026-12-01',
    valuation_age_days: 10,
    valuation_stale: false,
    current_value_available: true,
    valuation_message: null,
    notes: null,
    details: {},
    xirr_pct: '8.4%',
    ...overrides,
  };
}

test('matchesAssetSearch mirrors the Assets page fields and case-insensitive trim', () => {
  const item = asset({
    name: 'Wedding Chain',
    category: 'jewellery',
    owner_allocations: { Asha: 50, Meera: 50 },
    details: { asset_class: 'gold' },
    status: 'active',
  });
  for (const query of [
    'wedding',
    '  WEDDING CHAIN ',
    'jewellery',
    'silver / gold coins',
    'asha',
    'meera',
    'active',
  ]) {
    assert.equal(matchesAssetSearch(item, query), true, query);
  }
  assert.equal(matchesAssetSearch(item, 'sold'), false);
  assert.equal(matchesAssetSearch(item, 'stocks'), false);
  assert.equal(matchesAssetSearch(item, ''), true);
  assert.equal(matchesAssetSearch(item, '   '), true);
});

test('matchesAssetSearch ignores invalid class overrides and uses the default class label', () => {
  const item = asset({
    category: 'jewellery',
    details: { asset_class: 'bogus' },
  });
  assert.equal(matchesAssetSearch(item, 'jewellery'), true);
  assert.equal(matchesAssetSearch(item, 'silver / gold coins'), false);
  assert.equal(matchesAssetSearch({ ...item, details: { asset_class: 'gold' } }, 'silver / gold coins'), true);
  const prototypeOverride = asset({
    category: 'jewellery',
    details: { asset_class: 'constructor' },
  });
  assert.equal(matchesAssetSearch(prototypeOverride, 'jewellery'), true);
  assert.equal(matchesAssetSearch(prototypeOverride, 'constructor'), false);
});

test('filterAssets combines group pill and search while excluding non-matching rows', () => {
  const rows = [
    asset({ id: 1, name: 'Home', category: 'real_estate' }),
    asset({ id: 2, name: 'Gold coin', category: 'gold' }),
    asset({ id: 3, name: 'Chain', category: 'jewellery', details: { asset_class: 'gold' } }),
    asset({ id: 4, name: 'Chain', category: 'jewellery' }),
  ];
  assert.deepEqual(filterAssets(rows, { group: 'coins', search: '' }).map((a) => a.id), [2, 3]);
  assert.deepEqual(filterAssets(rows, { group: 'jewellery', search: '' }).map((a) => a.id), [4]);
  assert.deepEqual(filterAssets(rows, { group: 'coins', search: 'silver / gold coins' }).map((a) => a.id), [2, 3]);
  assert.deepEqual(filterAssets(rows, { group: 'jewellery', search: 'chain' }).map((a) => a.id), [4]);
  assert.deepEqual(filterAssets(rows, { group: 'all', search: 'home' }).map((a) => a.id), [1]);
  assert.deepEqual(filterAssets(rows, { group: 'all', search: 'nope' }), []);
});

test('summarizeAssets excludes unavailable assets from totals and signed gain', () => {
  const rows = [
    asset({ id: 1, invested_paise: 1_000_000, current_value_paise: 1_600_000 }),
    asset({ id: 2, invested_paise: 2_000_000, current_value_paise: 1_500_000 }),
    asset({
      id: 3,
      category: 'jewellery',
      invested_paise: 500_000,
      current_value_paise: 0,
      current_value_available: false,
    }),
  ];
  const summary = summarizeAssets(rows);
  assert.deepEqual(summary, {
    count: 3,
    totalValuePaise: 3_100_000,
    totalInvestedPaise: 3_000_000,
    gainLossPaise: 100_000,
    availableCount: 2,
    unavailableCount: 1,
    gainEligibleCount: 2,
    unknownCostCount: 0,
  });
  assert.equal(summary.gainLossPaise, summary.totalValuePaise - summary.totalInvestedPaise);
});

test('no-buy-price jewellery is excluded from gain but stays in total assets', () => {
  const rows = [
    asset({ id: 1, invested_paise: 1_000_000, current_value_paise: 1_200_000 }),
    asset({
      id: 2,
      category: 'jewellery',
      invested_paise: 0,
      current_value_paise: 3_000_000,
    }),
    asset({
      id: 3,
      category: 'jewellery',
      invested_paise: 500_000,
      current_value_paise: 0,
      current_value_available: false,
    }),
  ];
  const summary = summarizeAssets(rows);
  assert.deepEqual(summary, {
    count: 3,
    totalValuePaise: 4_200_000,
    totalInvestedPaise: 1_000_000,
    gainLossPaise: 200_000,
    availableCount: 2,
    unavailableCount: 1,
    gainEligibleCount: 1,
    unknownCostCount: 1,
  });
  assert.notEqual(summary.gainLossPaise, summary.totalValuePaise - summary.totalInvestedPaise);

  const card = gainLossCard(rows, 'active');
  assert.equal(card.value, '+₹2,000');
  assert.equal(card.valueClass, 'gain');
  assert.equal(card.hint, 'Excludes 1 unavailable asset · 1 without a buy price');

  const onlyNoBuyPrice = gainLossCard([rows[1]], 'active');
  assert.equal(onlyNoBuyPrice.value, '—');
  assert.equal(onlyNoBuyPrice.valueClass, 'muted');
  assert.equal(onlyNoBuyPrice.tone, 'neutral');
  assert.equal(onlyNoBuyPrice.hint, 'Excludes 1 without a buy price');

  // Other categories with zero cost still follow the row display (gain = current value).
  const zeroCostCash = gainLossCard(
    [asset({ category: 'cash', invested_paise: 0, current_value_paise: 50_000 })],
    'active',
  );
  assert.equal(zeroCostCash.value, '+₹500');
  assert.equal(zeroCostCash.hint, 'Current value − invested');
});

test('gainLossCard shows signed text and semantic tone for gains, losses and zero', () => {
  const gain = gainLossCard([
    asset({ invested_paise: 10_000_000, current_value_paise: 12_345_600 }),
  ], 'active');
  assert.equal(gain.label, 'Total gain / loss');
  assert.equal(gain.value, '+₹23,456');
  assert.equal(gain.valueClass, 'gain');
  assert.equal(gain.tone, 'green');
  assert.equal(gain.hint, 'Current value − invested');

  const loss = gainLossCard([
    asset({ invested_paise: 10_000_000, current_value_paise: 8_000_000 }),
  ], 'active');
  assert.equal(loss.value, '−₹20,000');
  assert.equal(loss.valueClass, 'loss');
  assert.equal(loss.tone, 'red');

  const flat = gainLossCard([
    asset({ invested_paise: 5_000_000, current_value_paise: 5_000_000 }),
  ], 'active');
  assert.equal(flat.value, '₹0');
  assert.equal(flat.valueClass, 'flat');
  assert.equal(flat.tone, 'neutral');
});

test('gainLossCard treats gains and losses below 50 paise as neutral ₹0', () => {
  for (const delta of [1, 49, -1, -49]) {
    const card = gainLossCard(
      [asset({ invested_paise: 1_000_000, current_value_paise: 1_000_000 + delta })],
      'active',
    );
    assert.equal(card.value, '₹0', `delta ${delta}`);
    assert.equal(card.valueClass, 'flat', `delta ${delta}`);
    assert.equal(card.tone, 'neutral', `delta ${delta}`);
  }

  const halfUpGain = gainLossCard(
    [asset({ invested_paise: 1_000_000, current_value_paise: 1_000_050 })],
    'active',
  );
  assert.equal(halfUpGain.value, '+₹1');
  assert.equal(halfUpGain.valueClass, 'gain');
  assert.equal(halfUpGain.tone, 'green');

  const halfUpLoss = gainLossCard(
    [asset({ invested_paise: 1_000_000, current_value_paise: 999_950 })],
    'active',
  );
  assert.equal(halfUpLoss.value, '−₹1');
  assert.equal(halfUpLoss.valueClass, 'loss');
  assert.equal(halfUpLoss.tone, 'red');
});

test('gainLossCard excludes unavailable assets and handles empty/non-active scopes', () => {
  const withUnavailable = gainLossCard(
    [
      asset({ invested_paise: 1_000_000, current_value_paise: 1_200_000 }),
      asset({ invested_paise: 500_000, current_value_paise: 0, current_value_available: false }),
      asset({ invested_paise: 500_000, current_value_paise: 0, current_value_available: false }),
    ],
    'active',
  );
  assert.equal(withUnavailable.value, '+₹2,000');
  assert.equal(withUnavailable.hint, 'Excludes 2 unavailable assets');

  const onlyUnavailable = gainLossCard(
    [asset({ current_value_paise: 0, current_value_available: false })],
    'active',
  );
  assert.equal(onlyUnavailable.value, '—');
  assert.equal(onlyUnavailable.tone, 'neutral');
  assert.equal(onlyUnavailable.hint, 'Value unavailable for matching assets');

  const empty = gainLossCard([], 'active');
  assert.equal(empty.value, '—');
  assert.equal(empty.hint, 'No matching assets');

  for (const status of ['sold', 'archived', 'all']) {
    const view = gainLossCard([asset({ current_value_paise: 2_000_000 })], status);
    assert.equal(view.value, '—', status);
    assert.equal(view.valueClass, 'muted', status);
    assert.equal(view.tone, 'neutral', status);
    assert.equal(view.hint, 'Shown for active assets only', status);
  }
});

test('xirrCardLabel uses Portfolio for all, Filtered for search, and group labels otherwise', () => {
  assert.equal(xirrCardLabel('all', ''), 'Portfolio XIRR');
  assert.equal(xirrCardLabel('all', '   '), 'Portfolio XIRR');
  assert.equal(xirrCardLabel('all', 'home'), 'Filtered XIRR');
  assert.equal(xirrCardLabel('real_estate', ''), 'Real Estate XIRR');
  assert.equal(xirrCardLabel('coins', ''), 'Silver / Gold Coins XIRR');
  assert.equal(xirrCardLabel('jewellery', ''), 'Jewellery XIRR');
  assert.equal(xirrCardLabel('debt', 'fd'), 'Debt XIRR');
});

function xirrData(overrides = {}) {
  return {
    xirr_pct: '12.4%',
    xirr_asset_count: 2,
    asset_count: 3,
    status: 'active',
    group: 'all',
    xirr_applicable: true,
    ...overrides,
  };
}

function view(overrides = {}) {
  return xirrCardView({
    status: 'active',
    group: 'all',
    search: '',
    loading: false,
    error: null,
    data: xirrData(),
    ...overrides,
  });
}

test('xirrCardView formats positive/negative values with counts and scoped note', () => {
  const positive = view();
  assert.equal(positive.label, 'Portfolio XIRR');
  assert.equal(positive.value, '12.4%');
  assert.equal(positive.valueClass, 'gain');
  assert.equal(positive.tone, 'green');
  assert.equal(positive.hint, 'Weighted across 2 of 3 assets');
  assert.match(positive.note, /Portfolio XIRR is money-weighted/);
  assert.match(positive.note, /across 2 of 3 active assets/);
  assert.match(positive.note, /Add a purchase date/);

  const negative = view({ data: xirrData({ xirr_pct: '-3.2%', xirr_asset_count: 3, asset_count: 3 }) });
  assert.equal(negative.value, '-3.2%');
  assert.equal(negative.valueClass, 'loss');
  assert.equal(negative.tone, 'red');
  assert.doesNotMatch(negative.note, /Add a purchase date/);

  const group = view({
    group: 'coins',
    data: xirrData({ xirr_pct: '9.1%', xirr_asset_count: 2, asset_count: 2 }),
  });
  assert.equal(group.label, 'Silver / Gold Coins XIRR');
  assert.match(group.note, /across 2 of 2 Silver \/ Gold Coins assets/);

  const filtered = view({
    search: 'home',
    data: xirrData({ xirr_pct: '14.9%', xirr_asset_count: 1, asset_count: 1 }),
  });
  assert.equal(filtered.label, 'Filtered XIRR');
  assert.match(filtered.note, /for matching active assets/);
  assert.match(filtered.note, /across 1 of 1 matching active assets/);
});

test('xirrCardView shows no-flow, short-history and empty hints without stale values', () => {
  const noFlows = view({
    data: xirrData({ xirr_pct: null, xirr_asset_count: 0, asset_count: 2 }),
  });
  assert.equal(noFlows.value, '—');
  assert.equal(noFlows.valueClass, 'muted');
  assert.equal(noFlows.tone, 'neutral');
  assert.equal(noFlows.hint, 'Add purchase dates or contribution history');
  assert.match(noFlows.note, /across 0 of 2 active assets/);

  const shortHistory = view({
    data: xirrData({ xirr_pct: null, xirr_asset_count: 1, asset_count: 1 }),
  });
  assert.equal(shortHistory.hint, 'Not enough dated history yet');
  assert.match(shortHistory.note, /At least 30 days/);

  const empty = view({
    data: xirrData({ xirr_pct: null, xirr_asset_count: 0, asset_count: 0 }),
  });
  assert.equal(empty.hint, 'No matching assets');
  assert.equal(empty.note, null);

  const loading = view({ loading: true, data: xirrData({ xirr_pct: '99.9%' }) });
  assert.equal(loading.value, '—');
  assert.equal(loading.tone, 'neutral');
  assert.equal(loading.hint, 'Updating XIRR…');
  assert.equal(loading.note, null);

  const error = view({ error: 'request failed', data: xirrData({ xirr_pct: '99.9%' }) });
  assert.equal(error.value, '—');
  assert.equal(error.tone, 'neutral');
  assert.equal(error.hint, 'Could not load XIRR');
  assert.equal(error.note, null);

  const missing = view({ data: null, loading: false, error: null });
  assert.equal(missing.value, '—');
  assert.equal(missing.hint, 'Loading XIRR…');
});

test('xirrCardView shows active-only policy for sold, archived and all statuses', () => {
  for (const status of ['sold', 'archived', 'all']) {
    const card = view({ status, data: xirrData({ xirr_pct: '22.0%' }) });
    assert.equal(card.value, '—', status);
    assert.equal(card.valueClass, 'muted', status);
    assert.equal(card.tone, 'neutral', status);
    assert.equal(card.hint, 'XIRR is shown for active assets only', status);
    assert.match(card.note, /Select Active/, status);
  }
});
