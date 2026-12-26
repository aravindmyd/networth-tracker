import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DONUT_CENTER,
  DONUT_RADIUS,
  DONUT_ROTATION_DEGREES,
  DONUT_VIEWBOX_SIZE,
  computeDonutGeometry,
  donutSegmentAtPoint,
  formatDonutShare,
  normalizeDonutFractions,
  placeDonutTooltip,
} from '../src/donutChart.ts';

const closeTo = (actual, expected, epsilon = 1e-6) => {
  assert.ok(
    Math.abs(actual - expected) <= epsilon,
    `expected ${actual} to be within ${epsilon} of ${expected}`,
  );
};

test('normalizeDonutFractions normalizes shares and handles invalid input', () => {
  assert.deepEqual(normalizeDonutFractions([]), []);
  assert.deepEqual(normalizeDonutFractions([{ share: 50 }, { share: 50 }]), [0.5, 0.5]);
  assert.deepEqual(normalizeDonutFractions([{ share: 1 }, { share: 3 }]), [0.25, 0.75]);
  assert.deepEqual(
    normalizeDonutFractions([
      { share: 0, value: 10 },
      { share: Number.NaN, value: 30 },
    ]),
    [0.25, 0.75],
  );
  assert.deepEqual(
    normalizeDonutFractions([
      { share: -5, value: -10 },
      { share: Number.POSITIVE_INFINITY, value: 0 },
    ]),
    [0, 0],
  );
  assert.deepEqual(normalizeDonutFractions([{ share: 0 }, { share: 0 }]), [0, 0]);
  // Already-normalized fractions are returned unchanged to avoid floating-point drift.
  const normalized = normalizeDonutFractions([{ share: 0.1 }, { share: 0.2 }, { share: 0.7 }]);
  assert.deepEqual(normalized, [0.1, 0.2, 0.7]);
});

test('shared donut constants describe the square viewBox and start rotation', () => {
  assert.equal(DONUT_VIEWBOX_SIZE, 160);
  assert.equal(DONUT_CENTER, 80);
  assert.equal(DONUT_ROTATION_DEGREES, -90);
});

test('computeDonutGeometry returns dash offsets, angles and arc midpoints', () => {
  const geometry = computeDonutGeometry([
    { share: 25 },
    { share: 25 },
    { share: 25 },
    { share: 25 },
  ]);
  const circumference = 2 * Math.PI * DONUT_RADIUS;
  closeTo(geometry.circumference, circumference);
  assert.equal(geometry.entries.length, 4);
  for (let index = 0; index < 4; index += 1) {
    const entry = geometry.entries[index];
    closeTo(entry.fraction, 0.25);
    closeTo(entry.startAngle, index * 90);
    closeTo(entry.endAngle, (index + 1) * 90);
    closeTo(entry.midAngle, index * 90 + 45);
    closeTo(entry.dashLength, circumference / 4);
    closeTo(entry.gapLength, (circumference * 3) / 4);
    closeTo(entry.offset, (circumference * index) / 4);
    assert.equal(entry.fullCircle, false);
  }
  const first = geometry.entries[0];
  closeTo(first.midX, 80 + DONUT_RADIUS * Math.sin(Math.PI / 4));
  closeTo(first.midY, 80 - DONUT_RADIUS * Math.cos(Math.PI / 4));
  const last = geometry.entries[3];
  closeTo(last.endAngle, 360);
});

test('computeDonutGeometry marks a single full-circle slice and sums tiny slices', () => {
  const single = computeDonutGeometry([{ share: 100 }]);
  assert.equal(single.entries.length, 1);
  assert.equal(single.entries[0].fullCircle, true);
  closeTo(single.entries[0].fraction, 1);
  closeTo(single.entries[0].dashLength, single.circumference);
  closeTo(single.entries[0].gapLength, 0);
  closeTo(single.entries[0].offset, 0);
  closeTo(single.entries[0].endAngle, 360);

  const tiny = computeDonutGeometry([
    { share: 99.99 },
    { share: 0.01 },
  ]);
  const totalDash = tiny.entries.reduce((sum, entry) => sum + entry.dashLength, 0);
  closeTo(totalDash, tiny.circumference, 1e-9);
  assert.ok(tiny.entries[1].dashLength > 0);
  closeTo(tiny.entries[1].startAngle, 359.964);
  closeTo(tiny.entries[1].endAngle, 360);
});

test('computeDonutGeometry keeps zero/negative shares safe and non-overlapping', () => {
  const geometry = computeDonutGeometry([
    { share: 0 },
    { share: -10 },
    { share: Number.NaN },
  ]);
  assert.equal(geometry.entries.length, 3);
  for (const entry of geometry.entries) {
    assert.equal(entry.fraction, 0);
    assert.equal(entry.dashLength, 0);
    assert.equal(entry.fullCircle, false);
    assert.ok(Number.isFinite(entry.midX) && Number.isFinite(entry.midY));
  }
});

test('donutSegmentAtPoint maps ring angles and ignores center/outside/non-finite points', () => {
  const geometry = computeDonutGeometry([
    { share: 25 },
    { share: 25 },
    { share: 25 },
    { share: 25 },
  ]);
  const entries = geometry.entries;
  assert.equal(donutSegmentAtPoint(0, -56, entries), 0);
  assert.equal(donutSegmentAtPoint(56, 0, entries), 1);
  assert.equal(donutSegmentAtPoint(0, 56, entries), 2);
  assert.equal(donutSegmentAtPoint(-56, 0, entries), 3);
  assert.equal(donutSegmentAtPoint(0, -39, entries), null);
  assert.equal(donutSegmentAtPoint(0, -75, entries), null);
  assert.equal(donutSegmentAtPoint(0, 0, entries), null);
  assert.equal(donutSegmentAtPoint(Number.NaN, 0, entries), null);
  assert.equal(donutSegmentAtPoint(0, Number.POSITIVE_INFINITY, entries), null);
  assert.equal(donutSegmentAtPoint(0, -56, []), null);
});

test('donutSegmentAtPoint supports full-circle, tiny and zero slices', () => {
  const single = computeDonutGeometry([{ share: 100 }]).entries;
  assert.equal(donutSegmentAtPoint(0, -56, single), 0);
  assert.equal(donutSegmentAtPoint(40, 30, single), 0);

  const many = computeDonutGeometry([
    { share: 50 },
    { share: 1 },
    { share: 1 },
    { share: 1 },
    { share: 1 },
    { share: 46 },
  ]).entries;
  for (let index = 0; index < many.length; index += 1) {
    const entry = many[index];
    const radians = (entry.midAngle * Math.PI) / 180;
    const dx = DONUT_RADIUS * Math.sin(radians);
    const dy = -DONUT_RADIUS * Math.cos(radians);
    assert.equal(donutSegmentAtPoint(dx, dy, many), index);
  }

  const withZero = computeDonutGeometry([
    { share: 50 },
    { share: 0 },
    { share: 50 },
  ]).entries;
  assert.equal(donutSegmentAtPoint(0, -56, withZero), 0);
  assert.equal(donutSegmentAtPoint(-56, 0, withZero), 2);
  assert.notEqual(donutSegmentAtPoint(56, 0, withZero), 1);
});

test('formatDonutShare formats percentages and avoids 0.0% for tiny slices', () => {
  assert.equal(formatDonutShare(0), '0.0%');
  assert.equal(formatDonutShare(-1), '0.0%');
  assert.equal(formatDonutShare(Number.NaN), '0.0%');
  assert.equal(formatDonutShare(0.421), '42.1%');
  assert.equal(formatDonutShare(0.0004), '<0.1%');
  assert.equal(formatDonutShare(0.001), '0.1%');
  assert.equal(formatDonutShare(1), '100.0%');
});

test('placeDonutTooltip centers, clamps and flips within the viewport', () => {
  const centered = placeDonutTooltip({
    anchorX: 500,
    anchorY: 300,
    tooltipWidth: 160,
    tooltipHeight: 60,
    viewportWidth: 1440,
    viewportHeight: 900,
  });
  assert.deepEqual(centered, { left: 420, top: 230, placement: 'above' });

  const leftEdge = placeDonutTooltip({
    anchorX: 30,
    anchorY: 300,
    tooltipWidth: 180,
    tooltipHeight: 60,
    viewportWidth: 1440,
    viewportHeight: 900,
  });
  assert.equal(leftEdge.left, 8);

  const rightEdge = placeDonutTooltip({
    anchorX: 1420,
    anchorY: 300,
    tooltipWidth: 180,
    tooltipHeight: 60,
    viewportWidth: 1440,
    viewportHeight: 900,
  });
  assert.equal(rightEdge.left, 1440 - 180 - 8);

  const nearHeader = placeDonutTooltip({
    anchorX: 500,
    anchorY: 90,
    tooltipWidth: 160,
    tooltipHeight: 60,
    viewportWidth: 1440,
    viewportHeight: 900,
  });
  assert.deepEqual(nearHeader, { left: 420, top: 100, placement: 'below' });

  const tinyViewport = placeDonutTooltip({
    anchorX: 390,
    anchorY: 285,
    tooltipWidth: 400,
    tooltipHeight: 80,
    viewportWidth: 390,
    viewportHeight: 300,
  });
  assert.equal(tinyViewport.left, 8);
  assert.ok(tinyViewport.top >= 8);
  assert.ok(tinyViewport.top + 80 <= 300 - 8);
  assert.ok(['above', 'below'].includes(tinyViewport.placement));
});

test('placeDonutTooltip chooses the roomier side when both above and below are blocked', () => {
  // Neither side can fully clear the 64px sticky header / 140px viewport; below has more room.
  const blocked = placeDonutTooltip({
    anchorX: 195,
    anchorY: 80,
    tooltipWidth: 180,
    tooltipHeight: 80,
    viewportWidth: 390,
    viewportHeight: 140,
    headerBottom: 64,
  });
  assert.equal(blocked.placement, 'below');
  assert.equal(blocked.left, 105);
  assert.equal(blocked.top, 52);
  assert.ok(blocked.top >= 8);
  assert.ok(blocked.top + 80 <= 140 - 8);

  // A header collision flips below when there is room below.
  const belowHeader = placeDonutTooltip({
    anchorX: 195,
    anchorY: 58,
    tooltipWidth: 180,
    tooltipHeight: 60,
    viewportWidth: 390,
    viewportHeight: 500,
    headerBottom: 56,
  });
  assert.equal(belowHeader.placement, 'below');
  assert.equal(belowHeader.top, 68);

  // With enough clearance above the header it stays above.
  const clearance = placeDonutTooltip({
    anchorX: 195,
    anchorY: 140,
    tooltipWidth: 180,
    tooltipHeight: 60,
    viewportWidth: 390,
    viewportHeight: 500,
    headerBottom: 56,
  });
  assert.equal(clearance.placement, 'above');
  assert.equal(clearance.top, 70);
});
