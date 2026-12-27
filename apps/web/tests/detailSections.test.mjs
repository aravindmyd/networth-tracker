import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ASSET_PANEL_META,
  BUSINESS_PANEL_META,
  LOAN_PANEL_META,
  assetOverviewGroups,
  availableAssetPanels,
  availableBusinessPanels,
  availableLoanPanels,
  businessOverviewGroups,
  loanOverviewGroups,
} from '../src/detailSections.ts';

const baseAsset = {
  status: 'active',
  isInvestment: false,
  isUnitsNavCategory: false,
  isMetal: false,
  isJewellery: false,
  isRealEstate: false,
  isRateDrivenRealEstate: false,
  hasDepositSummary: false,
};

function ids(groups) {
  return groups.map((group) => [group.id, group.cards.map((card) => card.id)]);
}

test('asset overview groups match category-specific actions and always keep records', () => {
  assert.deepEqual(ids(assetOverviewGroups({ ...baseAsset, isRealEstate: true })), [
    ['manage', ['property-rate', 'valuation', 'sale']],
    ['records', ['details', 'media', 'edit']],
  ]);
  assert.deepEqual(
    ids(assetOverviewGroups({ ...baseAsset, isRealEstate: true, isRateDrivenRealEstate: true })),
    [
      ['manage', ['property-rate', 'sale']],
      ['records', ['details', 'media', 'edit']],
    ],
  );
  assert.deepEqual(ids(assetOverviewGroups({ ...baseAsset, isMetal: true })), [
    ['manage', ['purchases', 'sale']],
    ['records', ['details', 'media', 'edit']],
  ]);
  assert.deepEqual(ids(assetOverviewGroups({ ...baseAsset, isJewellery: true })), [
    ['manage', ['sale']],
    ['records', ['details', 'media', 'edit']],
  ]);
  assert.deepEqual(
    ids(assetOverviewGroups({ ...baseAsset, hasDepositSummary: true })),
    [
      ['manage', ['deposit', 'sale']],
      ['records', ['details', 'media', 'edit']],
    ],
  );
  assert.deepEqual(ids(assetOverviewGroups({ ...baseAsset })), [
    ['manage', ['valuation', 'sale']],
    ['records', ['details', 'media', 'edit']],
  ]);
  assert.deepEqual(
    ids(assetOverviewGroups({ ...baseAsset, isInvestment: true, isUnitsNavCategory: true })),
    [
      ['manage', ['investment-statement', 'units-nav', 'members', 'monthly-plan']],
      ['records', ['details', 'media', 'edit']],
    ],
  );
  assert.deepEqual(
    ids(assetOverviewGroups({ ...baseAsset, isInvestment: true, isUnitsNavCategory: false })),
    [
      ['manage', ['investment-statement', 'members', 'monthly-plan']],
      ['records', ['details', 'media', 'edit']],
    ],
  );
});

test('sold and archived assets only expose details, media and edit', () => {
  for (const status of ['sold', 'archived']) {
    const groups = assetOverviewGroups({
      ...baseAsset,
      status,
      isRealEstate: true,
      isRateDrivenRealEstate: true,
    });
    assert.deepEqual(ids(groups), [['records', ['details', 'media', 'edit']]]);
    assert.deepEqual(availableAssetPanels({ ...baseAsset, status }), [
      'details',
      'media',
      'edit',
    ]);
  }
  assert.deepEqual(
    availableAssetPanels({ ...baseAsset, isInvestment: true, isUnitsNavCategory: true }),
    [
      'investment-statement',
      'units-nav',
      'members',
      'monthly-plan',
      'details',
      'media',
      'edit',
    ],
  );
});

test('loan overview groups cover active, paid and closed states', () => {
  assert.deepEqual(ids(loanOverviewGroups({ status: 'active', hasPayments: false })), [
    ['repayments', ['schedule', 'record-payment', 'prepayment', 'close']],
    ['records', ['details', 'edit', 'documents']],
  ]);
  assert.deepEqual(ids(loanOverviewGroups({ status: 'active', hasPayments: true })), [
    ['repayments', ['schedule', 'record-payment', 'prepayment', 'payments', 'close']],
    ['records', ['details', 'edit', 'documents']],
  ]);
  assert.deepEqual(ids(loanOverviewGroups({ status: 'closed', hasPayments: true })), [
    ['repayments', ['payments']],
    ['records', ['details', 'edit', 'documents']],
  ]);
  assert.deepEqual(ids(loanOverviewGroups({ status: 'closed', hasPayments: false })), [
    ['records', ['details', 'edit', 'documents']],
  ]);
  assert.deepEqual(
    availableLoanPanels({ status: 'closed', hasPayments: true }),
    ['payments', 'details', 'edit', 'documents'],
  );
});

test('business overview groups expose ledger and settings cards', () => {
  assert.deepEqual(ids(businessOverviewGroups()), [
    ['ledger', ['transactions', 'profit', 'members']],
    ['manage', ['edit']],
  ]);
  assert.deepEqual(availableBusinessPanels(), [
    'transactions',
    'profit',
    'members',
    'edit',
  ]);
});

test('panel metadata has a label, summary and action for every panel', () => {
  for (const meta of [
    ...Object.values(ASSET_PANEL_META),
    ...Object.values(LOAN_PANEL_META),
    ...Object.values(BUSINESS_PANEL_META),
  ]) {
    assert.ok(meta.label.length > 0, meta.id);
    assert.ok(meta.summary.length > 0, meta.id);
    assert.ok(meta.action.length > 0, meta.id);
  }
});
