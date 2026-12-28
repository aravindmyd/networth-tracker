import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CREDIT_CARD_ISSUERS,
  OTHER_ISSUER_OPTION,
  defaultCardOwner,
  isPresetIssuer,
} from '../src/creditCards.ts';

test('CREDIT_CARD_ISSUERS includes expected banks without duplicates', () => {
  const unique = new Set(CREDIT_CARD_ISSUERS);
  assert.equal(unique.size, CREDIT_CARD_ISSUERS.length);
  for (const bank of [
    'Axis Bank',
    'HDFC Bank',
    'ICICI Bank',
    'SBI Card',
    'Kotak Mahindra Bank',
    'HSBC',
    'American Express',
    'Equitas',
    'IndusInd Bank',
    'IDFC First Bank',
    'RBL Bank',
    'Standard Chartered',
    'Yes Bank',
    'Federal Bank',
    'AU Small Finance Bank',
    'OneCard',
    'PNB',
    'Slice',
  ]) {
    assert.ok(unique.has(bank), `missing issuer: ${bank}`);
  }
  assert.ok(!unique.has('Citi'));
  assert.ok(!unique.has(OTHER_ISSUER_OPTION));
});

test('isPresetIssuer matches preset banks and rejects custom or empty values', () => {
  assert.equal(isPresetIssuer('HDFC Bank'), true);
  assert.equal(isPresetIssuer('  Axis Bank  '), true);
  assert.equal(isPresetIssuer('OneCard'), true);
  assert.equal(isPresetIssuer('Local Co-op Bank'), false);
  assert.equal(isPresetIssuer('hdfc bank'), false);
  assert.equal(isPresetIssuer(''), false);
  assert.equal(isPresetIssuer('   '), false);
  assert.equal(isPresetIssuer(null), false);
  assert.equal(isPresetIssuer(undefined), false);
});

test('defaultCardOwner matches logged-in user case-insensitively among active owners', () => {
  const owners = [
    { name: 'Priya', active: true },
    { name: 'Aravind', active: true },
    { name: 'Inactive', active: false },
  ];
  assert.equal(defaultCardOwner(owners, 'aravind', 'Priya'), 'Aravind');
  assert.equal(defaultCardOwner(owners, '  PRIYA  ', 'Aravind'), 'Priya');
  assert.equal(defaultCardOwner(owners, 'inactive', 'Priya'), 'Priya');
});

test('defaultCardOwner falls back to defaultOwnerName then first active owner', () => {
  const owners = [
    { name: 'Old Member', active: false },
    { name: 'Priya', active: true },
    { name: 'Aravind', active: true },
  ];
  assert.equal(defaultCardOwner(owners, 'Unknown User', 'Aravind'), 'Aravind');
  assert.equal(defaultCardOwner(owners, 'Unknown User', 'Old Member'), 'Priya');
  assert.equal(defaultCardOwner(owners, null, ''), 'Priya');
  assert.equal(defaultCardOwner([{ name: 'Only Inactive', active: false }], 'Only Inactive'), '');
  assert.equal(defaultCardOwner([], 'Aravind', 'Priya'), '');
});
