import test from 'node:test';
import assert from 'node:assert/strict';
import { rupeesToPaise } from '../src/format.ts';
import {
  canUpsertRateHistory,
  MAX_RATE_HISTORY_ENTRIES,
  parseAreaSqft,
  parseRateHistory,
  parseRatePaise,
  realEstateValuePaise,
  upsertRateHistory,
} from '../src/realEstate.ts';

test('parseAreaSqft accepts bounded positive areas with up to 6 decimals', () => {
  assert.equal(parseAreaSqft('1200'), 1200);
  assert.equal(parseAreaSqft(' 1200.50 '), 1200.5);
  assert.equal(parseAreaSqft('0001.500000'), 1.5);
  assert.equal(parseAreaSqft('0.000001'), 0.000001);
  assert.equal(parseAreaSqft('10000000'), 10000000);
});

test('parseAreaSqft rejects zero, negatives, excess decimals, over-bound and malformed text', () => {
  for (const value of [
    '',
    '0',
    '0.000000',
    '-1',
    '1.1234567',
    '10000000.000001',
    '10000001',
    'abc',
    '1e3',
    '1,200',
  ]) {
    assert.equal(parseAreaSqft(value), null, value);
  }
});

test('parseRatePaise converts rupee inputs to bounded positive integer paise', () => {
  assert.equal(parseRatePaise('5000', rupeesToPaise), 500000);
  assert.equal(parseRatePaise('5000.50', rupeesToPaise), 500050);
  assert.equal(parseRatePaise('10000000', rupeesToPaise), 1_000_000_000);
  for (const value of ['', '0', '0.00', '-1', '10000000.01', '1.001', 'abc']) {
    assert.equal(parseRatePaise(value, rupeesToPaise), null, value);
  }
});

test('realEstateValuePaise rounds exactly half-up (0.5 paise -> 1)', () => {
  assert.equal(realEstateValuePaise('0.5', 1), 1);
  assert.equal(realEstateValuePaise('1.5', 1), 2);
  assert.equal(realEstateValuePaise('0.499999', 1), 0);
  assert.equal(realEstateValuePaise('0.000001', 500000), 1);
  assert.equal(realEstateValuePaise('0.000001', 499999), 0);
});

test('realEstateValuePaise handles six-decimal areas and leading zeros', () => {
  assert.equal(realEstateValuePaise('1.234567', 1_000_000), 1_234_567);
  assert.equal(realEstateValuePaise('0001.500000', 100_000), 150_000);
  assert.equal(realEstateValuePaise('000001.000000', 100_000), 100_000);
  assert.equal(realEstateValuePaise('1200.5', 500_000), 600_250_000);
});

test('realEstateValuePaise allows the exact max value and rejects overflow', () => {
  assert.equal(
    realEstateValuePaise('10000000', 900_000_000),
    9_000_000_000_000_000,
  );
  assert.equal(realEstateValuePaise('10000000', 900_000_001), null);
  assert.equal(realEstateValuePaise('10000000', 1_000_000_000), null);
  assert.equal(realEstateValuePaise('100', 1_000_000_001), null);
  assert.equal(realEstateValuePaise('100', 0), null);
  assert.equal(realEstateValuePaise('100', 1.5), null);
  assert.equal(realEstateValuePaise('0', 100_000), null);
});

test('parseRateHistory sorts valid entries and skips malformed or duplicate dates', () => {
  const parsed = parseRateHistory([
    { on: '2025-02-01', rate_paise_per_sqft: 450_000, note: ' Broker ' },
    { on: 'bad', rate_paise_per_sqft: 400_000 },
    { on: '2024-01-01', rate_paise_per_sqft: 400_000 },
    { on: '2024-01-01', rate_paise_per_sqft: 410_000 },
    { on: '2025-03-01', rate_paise_per_sqft: 0 },
    { on: '2025-04-01', rate_paise_per_sqft: 1_000_000_001 },
    'not-an-object',
  ]);
  assert.deepEqual(parsed, [
    { on: '2024-01-01', rate_paise_per_sqft: 400_000 },
    { on: '2025-02-01', rate_paise_per_sqft: 450_000, note: 'Broker' },
  ]);
});

test('upsertRateHistory preserves a same-date note when the new entry has no note', () => {
  const before = [
    { on: '2025-01-01', rate_paise_per_sqft: 400_000, note: 'Purchase quote' },
  ];
  const preserved = upsertRateHistory(before, {
    on: '2025-01-01',
    rate_paise_per_sqft: 425_000,
  });
  assert.deepEqual(preserved, [
    { on: '2025-01-01', rate_paise_per_sqft: 425_000, note: 'Purchase quote' },
  ]);
  const replaced = upsertRateHistory(preserved, {
    on: '2025-01-01',
    rate_paise_per_sqft: 430_000,
    note: 'New quote',
  });
  assert.deepEqual(replaced, [
    { on: '2025-01-01', rate_paise_per_sqft: 430_000, note: 'New quote' },
  ]);
  assert.deepEqual(before, [
    { on: '2025-01-01', rate_paise_per_sqft: 400_000, note: 'Purchase quote' },
  ]);
});

test('upsertRateHistory appends new dates chronologically without silent trimming', () => {
  const start = Date.UTC(2024, 0, 1);
  const entries = Array.from({ length: MAX_RATE_HISTORY_ENTRIES }, (_, index) => ({
    on: new Date(start + index * 86_400_000).toISOString().slice(0, 10),
    rate_paise_per_sqft: 400_000 + index,
  }));
  const added = upsertRateHistory(entries, {
    on: '2026-01-01',
    rate_paise_per_sqft: 500_000,
  });
  assert.equal(added.at(-1).on, '2026-01-01');
  assert.equal(added.length, MAX_RATE_HISTORY_ENTRIES + 1);
});

test('canUpsertRateHistory enforces the 500-entry cap but allows same-date replacement', () => {
  const entries = Array.from({ length: MAX_RATE_HISTORY_ENTRIES }, (_, index) => ({
    on: `2025-01-${String((index % 28) + 1).padStart(2, '0')}`,
    rate_paise_per_sqft: 400_000,
  }));
  assert.equal(canUpsertRateHistory([], '2025-01-01'), true);
  assert.equal(canUpsertRateHistory(entries.slice(0, 499), '2026-01-01'), true);
  assert.equal(canUpsertRateHistory(entries, '2026-01-01'), false);
  assert.equal(canUpsertRateHistory(entries, entries[0].on), true);
});
