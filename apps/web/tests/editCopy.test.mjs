import test from 'node:test';
import assert from 'node:assert/strict';
import { assetAddCopy, assetEditCopy, loanEditCopy } from '../src/editCopy.ts';

test('asset add copy is concise, category-specific, and keeps long XIRR help progressive', () => {
  const realEstate = assetAddCopy('real_estate');
  assert.match(realEstate.intro, /area × rate/i);
  assert.doesNotMatch(realEstate.intro, /Fixed deposit|FD|jewellery|purity|EPF|NPS/i);
  assert.ok(realEstate.intro.length < 220);
  assert.equal(realEstate.detailsHeading, 'Property cost & valuation');
  assert.equal(realEstate.acquiredHelp, undefined);

  const deposit = assetAddCopy('fd');
  assert.match(deposit.intro, /terms/i);
  assert.doesNotMatch(deposit.intro, /real estate|\bgold\b|jewellery|EPF/i);
  assert.equal(deposit.detailsHeading, 'Deposit terms & value');

  const rd = assetAddCopy('rd');
  assert.equal(rd.detailsHeading, 'Deposit terms & value');

  const gold = assetAddCopy('gold');
  assert.match(gold.intro, /weight and purity/i);
  assert.doesNotMatch(gold.intro, /real estate|fixed deposit|FD|jewellery/i);
  assert.equal(gold.detailsHeading, 'Metal holding & valuation');

  const silver = assetAddCopy('silver');
  assert.equal(silver.detailsHeading, 'Metal holding & valuation');

  const jewellery = assetAddCopy('jewellery');
  assert.match(jewellery.intro, /metal, quality and net weight/i);
  assert.doesNotMatch(jewellery.intro, /real estate|fixed deposit|EPF/i);
  assert.equal(jewellery.detailsHeading, 'Jewellery details & valuation');

  const stocks = assetAddCopy('stocks');
  assert.match(stocks.intro, /units × NAV/i);
  assert.equal(stocks.detailsHeading, 'Opening contribution & valuation');
  assert.match(stocks.acquiredHelp?.summary ?? '', /first contribution date/i);
  assert.match(stocks.acquiredHelp?.body ?? '', /XIRR/i);

  const mf = assetAddCopy('mutual_funds');
  assert.match(mf.intro, /units × NAV/i);
  assert.ok(mf.acquiredHelp);

  const epf = assetAddCopy('epf');
  assert.match(epf.intro, /retirement account/i);
  assert.equal(epf.detailsHeading, 'Opening contribution & dates');
  assert.match(epf.acquiredHelp?.body ?? '', /EPF\/NPS/i);

  const nps = assetAddCopy('nps');
  assert.ok(nps.acquiredHelp);

  const business = assetAddCopy('business');
  assert.match(business.intro, /capital account/i);
  assert.equal(business.detailsHeading, 'Opening capital & start date');

  const bank = assetAddCopy('bank');
  assert.equal(bank.detailsHeading, 'Account balance');

  const cash = assetAddCopy('cash');
  assert.equal(cash.detailsHeading, 'Cash balance');

  const other = assetAddCopy('other');
  assert.equal(other.detailsHeading, 'Value & dates');
});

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
