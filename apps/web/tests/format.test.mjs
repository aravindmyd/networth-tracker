import test from 'node:test';
import assert from 'node:assert/strict';
import {
  formatCompact,
  formatInr,
  formatInrFull,
  formatInrSummary,
} from '../src/format.ts';

test('formatInr and formatInrFull group Indian lakh and crore digits exactly', () => {
  assert.equal(formatInr(0), '₹0');
  assert.equal(formatInr(12345), '₹123.45');
  assert.equal(formatInrFull(12_345), '₹123.45');
  assert.equal(formatInr(1_000_000), '₹10,000');
  assert.equal(formatInrFull(1_000_000), '₹10,000');
  assert.equal(formatInr(10_188_573_00), '₹1,01,88,573');
  assert.equal(formatInrFull(10_188_573_00), '₹1,01,88,573');
  assert.equal(formatInr(1_000_000_000_00), '₹1,00,00,00,000');
  assert.equal(formatInrFull(1_000_000_000_00), '₹1,00,00,00,000');
});

test('formatInr and formatInrFull omit absent paise and keep sign', () => {
  assert.equal(formatInr(5_000), '₹50');
  assert.equal(formatInr(5_005), '₹50.05');
  assert.equal(formatInrFull(5_005), '₹50.05');
  assert.equal(formatInr(-5_000), '-₹50');
  assert.equal(formatInr(-5_005), '-₹50.05');
  assert.equal(formatInrFull(-5_005), '-₹50.05');
});

test('formatInrSummary rounds half-up to whole rupees and keeps sign', () => {
  assert.equal(formatInrSummary(0), '₹0');
  assert.equal(formatInrSummary(1), '₹0');
  assert.equal(formatInrSummary(49), '₹0');
  assert.equal(formatInrSummary(50), '₹1');
  assert.equal(formatInrSummary(149), '₹1');
  assert.equal(formatInrSummary(150), '₹2');
  assert.equal(formatInrSummary(12_345), '₹123');
  assert.equal(formatInrSummary(12_350), '₹124');
  assert.equal(formatInrSummary(-49), '₹0');
  assert.equal(formatInrSummary(-50), '-₹1');
  assert.equal(formatInrSummary(-12_350), '-₹124');
});

test('formatInrSummary groups lakh and crore whole rupees', () => {
  assert.equal(formatInrSummary(1_000_000_00), '₹10,00,000');
  assert.equal(formatInrSummary(2_001_472_352), '₹2,00,14,724');
  assert.equal(formatInrSummary(-2_001_472_352), '-₹2,00,14,724');
  assert.equal(formatInrSummary(1_000_000_000_00), '₹1,00,00,00,000');
  assert.equal(formatInrSummary(-1_000_000_000_00), '-₹1,00,00,00,000');
});

test('formatCompact keeps existing compact rules', () => {
  assert.equal(formatCompact(1_000_000_000), '₹1.00 Cr');
  assert.equal(formatCompact(1_000_000_00), '₹10.0 L');
  assert.equal(formatCompact(50_000), '₹500');
});
