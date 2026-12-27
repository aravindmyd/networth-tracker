import test from 'node:test';
import assert from 'node:assert/strict';
import { assetEditCopy, loanEditCopy } from '../src/editCopy.ts';

test('asset edit copy is concise and relevant to the current category and status', () => {
  const realEstate = assetEditCopy('real_estate', 'active');
  assert.match(realEstate.intro, /area × rate/i);
  assert.doesNotMatch(realEstate.intro, /Fixed deposit|jewellery|purity/i);
  assert.ok(realEstate.intro.length < 260);
  assert.equal(realEstate.detailsHeading, 'Property cost & valuation');

  const deposit = assetEditCopy('fd', 'active');
  assert.match(deposit.intro, /terms/i);
  assert.doesNotMatch(deposit.intro, /real estate|\bgold\b|jewellery/i);

  const gold = assetEditCopy('gold', 'active');
  assert.match(gold.intro, /weight × the latest rate/i);
  assert.doesNotMatch(gold.intro, /real estate|FD\/RD|fixed deposit/i);

  const jewellery = assetEditCopy('jewellery', 'active');
  assert.match(jewellery.intro, /net weight × the latest rate/i);
  assert.match(jewellery.intro, /buy price is optional/i);

  const stocks = assetEditCopy('stocks', 'active');
  assert.match(stocks.intro, /investment panels/i);
  assert.equal(stocks.detailsHeading, 'Ledger-backed value');

  const cash = assetEditCopy('cash', 'active');
  assert.match(cash.intro, /balance/i);
  assert.equal(cash.detailsHeading, 'Cash balance');

  const sold = assetEditCopy('real_estate', 'sold');
  assert.match(sold.intro, /Sold asset/i);
  assert.match(sold.intro, /locked/i);
  assert.doesNotMatch(sold.intro, /area × rate/i);
  assert.equal(sold.detailsHeading, 'Value & details');
});

test('loan edit copy distinguishes editable terms from locked terms', () => {
  const editable = loanEditCopy(true);
  assert.match(editable.intro, /before the first payment/i);
  assert.equal(editable.lockedNote, null);
  const locked = loanEditCopy(false);
  assert.match(locked.intro, /terms are locked/i);
  assert.match(locked.lockedNote ?? '', /locked/i);
  assert.match(locked.lockedNote ?? '', /close and re-add/i);
});
