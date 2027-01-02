import test from 'node:test';
import assert from 'node:assert/strict';
import { formatMomComparison, previousMonthBaseline } from '../src/comparisons.ts';

test('previousMonthBaseline returns null when history is empty or has no earlier month', () => {
  assert.equal(previousMonthBaseline([], '2027-01'), null);
  assert.equal(previousMonthBaseline([{ month: '2027-01' }], '2027-01'), null);
  assert.equal(previousMonthBaseline([{ month: '2027-02' }], '2027-01'), null);
});

test('previousMonthBaseline ignores same-month and future snapshots and picks latest prior', () => {
  const history = [
    { month: '2026-10', value: 1 },
    { month: '2027-01', value: 99 },
    { month: '2026-12', value: 3 },
    { month: '2026-11', value: 2 },
    { month: '2027-02', value: 100 },
  ];
  assert.deepEqual(previousMonthBaseline(history, '2027-01'), { month: '2026-12', value: 3 });
});

test('formatMomComparison returns muted empty object when baseline is missing or invalid', () => {
  assert.deepEqual(formatMomComparison(100_000, undefined, '2026-12'), { hintTone: 'muted' });
  assert.deepEqual(formatMomComparison(100_000, 90_000, undefined), { hintTone: 'muted' });
  assert.deepEqual(formatMomComparison(Number.NaN, 90_000, '2026-12'), { hintTone: 'muted' });
  assert.deepEqual(formatMomComparison(100_000, Number.POSITIVE_INFINITY, '2026-12'), {
    hintTone: 'muted',
  });
});

test('formatMomComparison handles no change cleanly', () => {
  assert.deepEqual(formatMomComparison(5_000_000, 5_000_000, '2026-12'), {
    hint: 'No change vs Dec',
    hintTone: 'muted',
  });
  assert.deepEqual(formatMomComparison(0, 0, '2026-12', false), {
    hint: 'No change vs Dec',
    hintTone: 'muted',
  });
});

test('formatMomComparison formats increase and decrease with rupee amount and percentage', () => {
  // Higher is better (assets, net worth, invested)
  assert.deepEqual(formatMomComparison(11_000_000, 10_000_000, '2026-11', true), {
    hint: '↑ ₹10,000 (10.0%) vs Nov',
    hintTone: 'positive',
    title: '₹10,000 higher than November 2026',
  });
  assert.deepEqual(formatMomComparison(9_500_000, 10_000_000, '2026-12', true), {
    hint: '↓ ₹5,000 (5.0%) vs Dec',
    hintTone: 'negative',
    title: '₹5,000 lower than December 2026',
  });
});

test('formatMomComparison flips tone when higherIsBetter is false (liabilities)', () => {
  // Debt decrease is positive (green)
  assert.deepEqual(formatMomComparison(4_000_000, 5_000_000, '2026-11', false), {
    hint: '↓ ₹10,000 (20.0%) vs Nov',
    hintTone: 'positive',
    title: '₹10,000 lower than November 2026',
  });
  // Debt increase is negative (red)
  assert.deepEqual(formatMomComparison(5_500_000, 5_000_000, '2026-12', false), {
    hint: '↑ ₹5,000 (10.0%) vs Dec',
    hintTone: 'negative',
    title: '₹5,000 higher than December 2026',
  });
});

test('formatMomComparison handles zero previous value without NaN or Infinity percent', () => {
  assert.deepEqual(formatMomComparison(5_000_000, 0, '2026-12', true), {
    hint: '↑ ₹50,000 vs Dec',
    hintTone: 'positive',
    title: '₹50,000 higher than December 2026',
  });
  assert.deepEqual(formatMomComparison(5_000_000, 0, '2026-12', false), {
    hint: '↑ ₹50,000 vs Dec',
    hintTone: 'negative',
    title: '₹50,000 higher than December 2026',
  });
});

test('formatMomComparison handles negative previous value with absolute percentage base', () => {
  assert.deepEqual(formatMomComparison(-5_000_000, -10_000_000, '2026-12', true), {
    hint: '↑ ₹50,000 (50.0%) vs Dec',
    hintTone: 'positive',
    title: '₹50,000 higher than December 2026',
  });
});
