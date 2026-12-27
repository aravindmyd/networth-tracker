import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  addDepositMonths,
  computeDepositSummary,
  daysBetweenIso,
  parseDepositRatePct,
  parseIsoDate,
  parseTenureMonths,
} from '../src/deposits.ts';

const TODAY = '2026-12-26';
const FD_BASE = {
  principal_paise: 100000,
  annual_rate_pct: '12',
  start_on: '2025-01-01',
  tenure_months: 12,
};
const RD_BASE = {
  monthly_installment_paise: 500000,
  annual_rate_pct: '7',
  start_on: '2025-01-15',
  tenure_months: 12,
};

test('parseDepositRatePct accepts 0–100 with up to 4 decimals and canonicalises', () => {
  assert.equal(parseDepositRatePct('7.2500'), '7.25');
  assert.equal(parseDepositRatePct(' 0 '), '0');
  assert.equal(parseDepositRatePct('100'), '100');
  assert.equal(parseDepositRatePct('.5'), '0.5');
  assert.equal(parseDepositRatePct('0007.50'), '7.5');
  assert.equal(parseDepositRatePct('00.50'), '0.5');
  for (const value of [
    '',
    '-1',
    '100.01',
    '7.12345',
    'abc',
    '1e2',
    '1E+1',
    '+7.5',
    '-0',
    '1_0',
    '7.',
    '.',
    '5e-1',
    '1,000',
  ]) {
    assert.equal(parseDepositRatePct(value), null, value);
  }
});

test('parseTenureMonths bounds 1–600 and addDepositMonths clamps month end', () => {
  assert.equal(parseTenureMonths('12'), 12);
  assert.equal(parseTenureMonths('600'), 600);
  for (const value of ['', '0', '601', '1.5', '-12', 'abc']) {
    assert.equal(parseTenureMonths(value), null, value);
  }
  assert.equal(addDepositMonths('2025-01-31', 1), '2025-02-28');
  assert.equal(addDepositMonths('2024-01-31', 1), '2024-02-29');
  assert.equal(addDepositMonths('2025-01-01', 12), '2026-01-01');
  assert.equal(addDepositMonths('9999-12-31', 1), null);
  assert.equal(addDepositMonths('0001-01-31', 1), '0001-02-28');
  assert.equal(addDepositMonths('0004-01-31', 1), '0004-02-29');
  assert.equal(parseIsoDate('2025-02-29'), null);
  assert.equal(parseIsoDate('2024-02-29'), '2024-02-29');
  assert.equal(parseIsoDate('0000-01-01'), null);
  assert.equal(parseIsoDate('0099-12-31'), '0099-12-31');
  assert.equal(parseIsoDate('0001-01-01'), '0001-01-01');
  assert.equal(daysBetweenIso('2024-01-01', '2025-01-01'), 366);
  assert.equal(daysBetweenIso('0001-01-01', '0001-02-01'), 31);
  assert.equal(daysBetweenIso('0099-12-31', '0100-01-01'), 1);
});

test('FD compounding formulas and maturity cap match server worked examples', () => {
  const expected = {
    simple: 112000,
    annual: 112000,
    half_yearly: 112360,
    quarterly: 112551,
    monthly: 112683,
  };
  for (const [frequency, maturity] of Object.entries(expected)) {
    const summary = computeDepositSummary(
      { ...FD_BASE, compounding_frequency: frequency },
      'fd',
      '2026-01-01',
    );
    assert.ok(summary, frequency);
    assert.equal(summary.maturity_value_paise, maturity, frequency);
    assert.equal(summary.current_value_paise, maturity, frequency);
    assert.equal(summary.invested_paise, 100000);
    assert.equal(summary.accrued_interest_paise, maturity - 100000);
    assert.equal(summary.progress_pct, '100.0%');
    assert.equal(summary.status, 'matured');
  }
  const mid = computeDepositSummary(FD_BASE, 'fd', '2025-07-02');
  assert.ok(mid);
  assert.equal(mid.current_value_paise, 106073);
  assert.equal(mid.maturity_value_paise, 112551);
  assert.equal(mid.progress_pct, '49.9%');
  assert.equal(mid.status, 'active');
  const before = computeDepositSummary(FD_BASE, 'fd', '2024-12-31');
  assert.ok(before);
  assert.equal(before.current_value_paise, 100000);
  assert.equal(before.status, 'upcoming');
  const after = computeDepositSummary(FD_BASE, 'fd', '2026-06-01');
  assert.ok(after);
  assert.equal(after.current_value_paise, 112551);
});

test('FD periodic payout keeps current value at principal and reports total interest', () => {
  const summary = computeDepositSummary(
    {
      ...FD_BASE,
      payout_frequency: 'periodic',
      compounding_frequency: 'simple',
    },
    'fd',
    '2025-07-02',
  );
  assert.ok(summary);
  assert.equal(summary.maturity_value_paise, 100000);
  assert.equal(summary.current_value_paise, 100000);
  assert.equal(summary.accrued_interest_paise, 0);
  assert.equal(summary.total_interest_paise, 12000);
});

test('FD ACT/365 leap year and half-up paise precision', () => {
  const leap = computeDepositSummary(
    {
      principal_paise: 100000,
      annual_rate_pct: '10',
      start_on: '2024-01-01',
      tenure_months: 12,
      compounding_frequency: 'annual',
    },
    'fd',
    '2025-01-01',
  );
  assert.ok(leap);
  assert.equal(leap.maturity_value_paise, 110029);

  const simple = {
    principal_paise: 100,
    annual_rate_pct: '1',
    start_on: '2025-01-01',
    tenure_months: 12,
    compounding_frequency: 'simple',
  };
  assert.equal(computeDepositSummary(simple, 'fd', '2025-07-02')?.current_value_paise, 100);
  assert.equal(computeDepositSummary(simple, 'fd', '2025-07-03')?.current_value_paise, 101);
});

test('RD quarterly/simple maturity, installment accrual and statuses match server', () => {
  const mat = computeDepositSummary(RD_BASE, 'rd', '2026-01-15');
  assert.ok(mat);
  assert.equal(mat.maturity_value_paise, 6232004);
  assert.equal(mat.current_value_paise, 6232004);
  assert.equal(mat.invested_paise, 6000000);
  assert.equal(mat.accrued_interest_paise, 232004);
  assert.equal(mat.total_interest_paise, 232004);
  assert.equal(mat.installments_paid, 12);
  assert.equal(mat.status, 'matured');

  const mid = computeDepositSummary(RD_BASE, 'rd', '2025-06-15');
  assert.ok(mid);
  assert.equal(mid.installments_paid, 6);
  assert.equal(mid.invested_paise, 3000000);
  assert.equal(mid.current_value_paise, 3043711);
  assert.equal(mid.accrued_interest_paise, 43711);
  assert.equal(mid.progress_pct, '41.4%');
  assert.equal(mid.status, 'active');

  const before = computeDepositSummary(RD_BASE, 'rd', '2025-01-14');
  assert.ok(before);
  assert.equal(before.installments_paid, 0);
  assert.equal(before.current_value_paise, 0);
  assert.equal(before.invested_paise, 0);
  assert.equal(before.status, 'upcoming');

  const simple = computeDepositSummary(
    { ...RD_BASE, compounding_frequency: 'simple' },
    'rd',
    '2026-01-15',
  );
  assert.ok(simple);
  assert.equal(simple.maturity_value_paise, 6228411);
});

test('invalid or legacy deposit details return null instead of throwing', () => {
  assert.equal(computeDepositSummary({ branch: 'main' }, 'fd', TODAY), null);
  assert.equal(computeDepositSummary(null, 'fd', TODAY), null);
  assert.equal(computeDepositSummary({ ...FD_BASE, principal_paise: 0 }, 'fd', TODAY), null);
  assert.equal(computeDepositSummary({ ...FD_BASE, annual_rate_pct: 101 }, 'fd', TODAY), null);
  assert.equal(
    computeDepositSummary(
      { ...FD_BASE, payout_frequency: 'periodic', compounding_frequency: 'quarterly' },
      'fd',
      TODAY,
    ),
    null,
  );
  assert.equal(
    computeDepositSummary({ ...RD_BASE, payout_frequency: 'periodic' }, 'rd', TODAY),
    null,
  );
  assert.equal(
    computeDepositSummary({ ...FD_BASE, maturity_on: '2026-02-01' }, 'fd', TODAY),
    null,
  );
  assert.equal(computeDepositSummary(FD_BASE, 'fd', 'not-a-date'), null);
});

test('maturity_on-only input derives tenure months', () => {
  const summary = computeDepositSummary(
    {
      principal_paise: 100000,
      annual_rate_pct: '7',
      start_on: '2025-01-31',
      maturity_on: '2025-02-28',
    },
    'fd',
    TODAY,
  );
  assert.ok(summary);
  assert.equal(summary.tenure_months, 1);
  assert.equal(summary.start_on, '2025-01-31');
  assert.equal(summary.maturity_on, '2025-02-28');
});


test('periodic FD preview caps total interest and rejects overflow like the server', () => {
  assert.equal(
    computeDepositSummary(
      {
        principal_paise: 9_000_000_000_000_000,
        annual_rate_pct: '100',
        start_on: '2025-01-01',
        tenure_months: 600,
        compounding_frequency: 'simple',
        payout_frequency: 'periodic',
      },
      'fd',
      '2026-12-26',
    ),
    null,
  );
  assert.equal(
    computeDepositSummary(
      {
        principal_paise: 9_000_000_000_000_000,
        annual_rate_pct: '100',
        start_on: '2025-01-01',
        tenure_months: 12,
        compounding_frequency: 'simple',
        payout_frequency: 'periodic',
      },
      'fd',
      '2026-01-01',
    )?.total_interest_paise,
    9_000_000_000_000_000,
  );
  // RD cumulative commitment / maturity above the value cap returns null (no unsafe ints).
  assert.equal(
    computeDepositSummary(
      {
        monthly_installment_paise: 9_000_000_000_000_000,
        annual_rate_pct: '7',
        start_on: '2025-01-01',
        tenure_months: 12,
      },
      'rd',
      '2026-12-26',
    ),
    null,
  );
});

test('shared Python-generated deposit vectors match frontend preview exactly', () => {
  const fixtureUrl = new URL('../../../tests/fixtures/deposit_vectors.json', import.meta.url);
  const data = JSON.parse(readFileSync(fixtureUrl, 'utf8'));
  assert.ok(data.valid.length > 100);
  assert.ok(data.invalid.length > 0);
  for (const c of data.valid) {
    assert.deepEqual(
      computeDepositSummary(c.details, c.category, c.as_of),
      c.summary,
      c.name,
    );
    const summary = computeDepositSummary(c.details, c.category, c.as_of);
    for (const key of [
      'principal_paise',
      'monthly_installment_paise',
      'maturity_value_paise',
      'current_value_paise',
      'invested_paise',
      'total_committed_paise',
      'accrued_interest_paise',
      'total_interest_paise',
    ]) {
      const value = summary[key];
      if (value !== null && value !== undefined) {
        assert.ok(Number.isSafeInteger(value), `${c.name}:${key} unsafe ${value}`);
      }
    }
  }
  for (const c of data.invalid) {
    assert.equal(
      computeDepositSummary(c.details, c.category, c.as_of),
      null,
      c.name,
    );
  }
});
