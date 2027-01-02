import test from 'node:test';
import assert from 'node:assert/strict';
import { buildLatestMemberShare, snapshotChartState } from '../src/snapshotState.ts';

test('snapshotChartState returns empty for zero, negative, and non-finite counts', () => {
  assert.equal(snapshotChartState(0), 'empty');
  assert.equal(snapshotChartState(-1), 'empty');
  assert.equal(snapshotChartState(0.9), 'empty');
  assert.equal(snapshotChartState(Number.NaN), 'empty');
  assert.equal(snapshotChartState(Number.POSITIVE_INFINITY), 'empty');
  assert.equal(snapshotChartState(Number.NEGATIVE_INFINITY), 'empty');
});

test('snapshotChartState returns single only for one recorded snapshot', () => {
  assert.equal(snapshotChartState(1), 'single');
  assert.equal(snapshotChartState(1.9), 'single');
});

test('snapshotChartState returns trend for two or more recorded snapshots', () => {
  assert.equal(snapshotChartState(2), 'trend');
  assert.equal(snapshotChartState(12), 'trend');
  assert.equal(snapshotChartState(36), 'trend');
});

test('buildLatestMemberShare returns null when no scoped owner snapshots exist', () => {
  assert.equal(buildLatestMemberShare([]), null);
  assert.equal(
    buildLatestMemberShare([
      { owner: 'Priya', snapshots: [] },
      { owner: 'Aravind', snapshots: [] },
    ]),
    null,
  );
});

test('buildLatestMemberShare picks the latest month and sorts largest contribution first', () => {
  const share = buildLatestMemberShare([
    {
      owner: 'Priya',
      snapshots: [
        { month: '2026-08', net_worth_paise: 100_000 },
        { month: '2026-09', net_worth_paise: 300_000 },
      ],
    },
    {
      owner: 'Aravind',
      snapshots: [
        { month: '2026-08', net_worth_paise: 200_000 },
        { month: '2026-09', net_worth_paise: 700_000 },
      ],
    },
  ]);
  assert.ok(share);
  assert.equal(share.month, '2026-09');
  assert.equal(share.totalPaise, 1_000_000);
  assert.deepEqual(share.items, [
    { owner: 'Aravind', netWorthPaise: 700_000, sharePct: 70, barWidthPct: 70 },
    { owner: 'Priya', netWorthPaise: 300_000, sharePct: 30, barWidthPct: 30 },
  ]);
});

test('buildLatestMemberShare clamps negative net worth out of positive stacked bar share', () => {
  const share = buildLatestMemberShare([
    { owner: 'A', snapshots: [{ month: '2026-10', net_worth_paise: 500_000 }] },
    { owner: 'B', snapshots: [{ month: '2026-10', net_worth_paise: -100_000 }] },
  ]);
  assert.ok(share);
  assert.equal(share.totalPaise, 400_000);
  assert.deepEqual(share.items, [
    { owner: 'A', netWorthPaise: 500_000, sharePct: 100, barWidthPct: 100 },
    { owner: 'B', netWorthPaise: -100_000, sharePct: 0, barWidthPct: 0 },
  ]);
});
