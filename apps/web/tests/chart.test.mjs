import test from 'node:test';
import assert from 'node:assert/strict';
import { nearestPointIndex, niceChartScale } from '../src/chartScale.ts';
import { formatCompact } from '../src/format.ts';

function assertSafeNumbers(scale) {
  assert.ok(Number.isFinite(scale.min), 'min finite');
  assert.ok(Number.isFinite(scale.max), 'max finite');
  assert.ok(scale.max >= scale.min, 'max >= min');
  assert.ok(Array.isArray(scale.ticks) && scale.ticks.length >= 1, 'has ticks');
  for (const tick of scale.ticks) assert.ok(Number.isFinite(tick), 'tick finite');
  assert.ok(scale.ticks.length <= 64);
}

function assertClean(scale, values) {
  assertSafeNumbers(scale);
  const dataMin = Math.min(...values);
  const dataMax = Math.max(...values);
  assert.ok(scale.min <= dataMin, `axis min ${scale.min} includes data min ${dataMin}`);
  assert.ok(scale.max >= dataMax, `axis max ${scale.max} includes data max ${dataMax}`);
  const span = scale.max - scale.min;
  assert.ok(Number.isFinite(span) && span > 0, 'finite positive domain span');
  const epsilon = Math.max(1, Math.abs(span) * 1e-9);
  for (const tick of scale.ticks) {
    assert.ok(tick >= scale.min - epsilon, `tick ${tick} >= min`);
    assert.ok(tick <= scale.max + epsilon, `tick ${tick} <= max`);
  }
}

function assertUniqueLabels(scale) {
  const labels = scale.ticks.map(formatCompact);
  assert.equal(new Set(labels).size, labels.length, labels.join(' / '));
  return labels;
}

test('niceChartScale builds rounded ticks covering a normal series', () => {
  const values = [100000000, 125000000, 118000000, 145000000, 160000000];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.ticks.length >= 3 && scale.ticks.length <= 7);
  const labels = assertUniqueLabels(scale);
  assert.ok(labels.every((label) => label.includes('L')));
  const step = scale.ticks[1] - scale.ticks[0];
  for (let i = 2; i < scale.ticks.length; i += 1) {
    assert.ok(Math.abs((scale.ticks[i] - scale.ticks[i - 1]) - step) < 1e-6);
  }
});

test('niceChartScale keeps ultra-narrow crore ranges near the data with unique labels', () => {
  const values = [6185579614, 6185579714];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.max - scale.min < 1000, `domain stayed tight: ${scale.max - scale.min}`);
  const labels = assertUniqueLabels(scale);
  assert.ok(labels.length <= 2);
  assert.ok(labels.every((label) => label === '₹6.19 Cr'));
});

test('niceChartScale keeps ultra-narrow lakh ranges near the data with unique labels', () => {
  const values = [500000000, 500000100];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.max - scale.min < 1000, `domain stayed tight: ${scale.max - scale.min}`);
  const labels = assertUniqueLabels(scale);
  assert.ok(labels.length <= 2);
  assert.ok(labels.every((label) => label === '₹50.0 L'));
});

test('niceChartScale does not distort the compact-unit boundary range to zero/two million', () => {
  const values = [950000, 1050000];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.min > 800000, `min near range: ${scale.min}`);
  assert.ok(scale.max < 1200000, `max near range: ${scale.max}`);
  assert.ok(scale.max - scale.min < 200000);
  const labels = assertUniqueLabels(scale);
  assert.ok(labels.every((label) => label !== '₹0'));
  assert.ok(labels.length <= 3);
});

test('niceChartScale handles another narrow band across the 10k compact threshold', () => {
  const values = [990000, 1010000];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.max - scale.min < 100000);
  assertUniqueLabels(scale);
});

test('niceChartScale pads a single non-zero value', () => {
  const values = [500000000];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.min < 500000000);
  assert.ok(scale.max > 500000000);
  assert.ok(scale.ticks.length >= 2);
  assertUniqueLabels(scale);
});

test('niceChartScale handles negative single values and negative series', () => {
  const single = [-500000000];
  const singleScale = niceChartScale(single, 4, formatCompact);
  assertClean(singleScale, single);
  assert.ok(singleScale.min < -500000000 && singleScale.max > -500000000);
  assertUniqueLabels(singleScale);

  const series = [-90000000, -45000000, -12000000];
  const seriesScale = niceChartScale(series, 4, formatCompact);
  assertClean(seriesScale, series);
  assert.ok(seriesScale.ticks.every((tick) => tick <= 0));
  assertUniqueLabels(seriesScale);
});

test('niceChartScale handles an all-zero series with a centred zero tick', () => {
  const scale = niceChartScale([0, 0, 0], 4, formatCompact);
  assert.deepEqual(scale, { min: -1, max: 1, ticks: [0] });
  assert.deepEqual(scale.ticks.map(formatCompact), ['₹0']);
});

test('niceChartScale handles mixed-sign net worth with unique labels', () => {
  const values = [-25000000, 0, 40000000, 90000000];
  const scale = niceChartScale(values, 4, formatCompact);
  assertClean(scale, values);
  assert.ok(scale.min < 0 && scale.max > 0);
  assertUniqueLabels(scale);
});

test('niceChartScale returns a safe fallback for empty and non-finite input', () => {
  assert.deepEqual(niceChartScale([]), { min: 0, max: 0, ticks: [0] });
  assert.deepEqual(niceChartScale([NaN, Infinity, -Infinity]), {
    min: 0,
    max: 0,
    ticks: [0],
  });
  const withFinite = niceChartScale([NaN, 100, Infinity], 4, formatCompact);
  assertClean(withFinite, [100]);
  assertUniqueLabels(withFinite);
});

test('niceChartScale does not hang or overflow on huge and near-MAX_VALUE inputs', () => {
  const cases = [
    [-1e308, 1e308],
    [1e308, -1e308],
    [Number.MAX_VALUE, Number.MAX_VALUE],
    [-Number.MAX_VALUE, -Number.MAX_VALUE],
    [Number.MAX_VALUE - 1e292, Number.MAX_VALUE],
    [1e307, 1.1e307],
    [1e-320, 2e-320],
    [Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER + 100],
  ];
  for (const values of cases) {
    const start = Date.now();
    const scale = niceChartScale(values, 4, formatCompact);
    assert.ok(Date.now() - start < 1000, `fast for ${String(values)}`);
    assertSafeNumbers(scale);
    const labels = assertUniqueLabels(scale);
    assert.ok(labels.length >= 1);
    const finiteTicks = scale.ticks.filter((tick) => Number.isFinite(tick));
    assert.equal(finiteTicks.length, scale.ticks.length);
    if (scale.max > scale.min) {
      assert.ok(Number.isFinite(scale.max - scale.min));
    }
  }
});

test('nearestPointIndex maps pointer x to the closest snapshot without overlap gaps', () => {
  const left = 60;
  const right = 310;
  assert.equal(nearestPointIndex(0, 100, left, right), null);
  assert.equal(nearestPointIndex(Number.NaN, 100, left, right), null);
  assert.equal(nearestPointIndex(5, Number.NaN, left, right), null);
  assert.equal(nearestPointIndex(1, left + 10, left, right), 0);
  assert.equal(nearestPointIndex(5, left, left, right), 0);
  assert.equal(nearestPointIndex(5, right, left, right), 4);
  assert.equal(nearestPointIndex(5, left - 12, left, right), 0);
  assert.equal(nearestPointIndex(5, left - 13, left, right), null);
  assert.equal(nearestPointIndex(5, right + 12, left, right), 4);
  assert.equal(nearestPointIndex(5, right + 13, left, right), null);
  assert.equal(nearestPointIndex(22, left + (right - left) / 2, left, right), 11);
  for (let index = 0; index < 22; index += 1) {
    const x = left + (index * (right - left)) / 21;
    assert.equal(nearestPointIndex(22, x, left, right), index);
  }
});
