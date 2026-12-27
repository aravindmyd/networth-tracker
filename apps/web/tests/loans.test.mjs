import test from 'node:test';
import assert from 'node:assert/strict';
import { weightedInterestRate } from '../src/loans.ts';

test('weightedInterestRate returns null for empty list', () => {
  assert.equal(weightedInterestRate([]), null);
});

test('weightedInterestRate returns null when all loans have zero or negative balance', () => {
  assert.equal(
    weightedInterestRate([
      { outstanding_principal_paise: 0, annual_rate_pct: 12 },
      { outstanding_principal_paise: -5000, annual_rate_pct: 10 },
    ]),
    null,
  );
});

test('weightedInterestRate returns exact rate for a single loan', () => {
  assert.equal(
    weightedInterestRate([{ outstanding_principal_paise: 100_000, annual_rate_pct: 10.5 }]),
    10.5,
  );
  assert.equal(
    weightedInterestRate([{ outstanding_principal_paise: 100_000, annual_rate_pct: '8.75' }]),
    8.75,
  );
});

test('weightedInterestRate computes balance-weighted average across multiple loans', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 300_000, annual_rate_pct: 8 },
    { outstanding_principal_paise: 100_000, annual_rate_pct: 12 },
  ]);
  // (300000 * 8 + 100000 * 12) / 400000 = 3600000 / 400000 = 9
  assert.equal(result, 9);
});

test('weightedInterestRate includes 0% interest loan with positive balance', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 100_000, annual_rate_pct: 12 },
    { outstanding_principal_paise: 100_000, annual_rate_pct: 0 },
  ]);
  assert.equal(result, 6);
});

test('weightedInterestRate excludes loans with missing, null, blank, NaN or negative rates', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 200_000, annual_rate_pct: 10 },
    { outstanding_principal_paise: 500_000, annual_rate_pct: null },
    { outstanding_principal_paise: 500_000, annual_rate_pct: undefined },
    { outstanding_principal_paise: 500_000, annual_rate_pct: '' },
    { outstanding_principal_paise: 500_000, annual_rate_pct: '   ' },
    { outstanding_principal_paise: 500_000, annual_rate_pct: Number.NaN },
    { outstanding_principal_paise: 500_000, annual_rate_pct: Number.POSITIVE_INFINITY },
    { outstanding_principal_paise: 500_000, annual_rate_pct: -2 },
    { outstanding_principal_paise: 0, annual_rate_pct: 18 },
  ]);
  assert.equal(result, 10);
});

test('weightedInterestRate returns null when no positive-balance loan has a valid rate', () => {
  assert.equal(
    weightedInterestRate([
      { outstanding_principal_paise: 100_000, annual_rate_pct: null },
      { outstanding_principal_paise: 200_000, annual_rate_pct: Number.NaN },
    ]),
    null,
  );
});
