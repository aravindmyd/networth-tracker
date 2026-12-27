import test from 'node:test';
import assert from 'node:assert/strict';
import { snapshotChartState } from '../src/snapshotState.ts';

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
