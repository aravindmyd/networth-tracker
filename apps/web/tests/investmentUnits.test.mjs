import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  computeUnitsNavValuePaise,
  formatInrBig,
  formatNavPaiseRupees,
  navPaiseToRupeesInput,
  parseUnitsNavInputs,
  unitsToInput,
} from '../src/investmentUnits.ts';

test('parseUnitsNavInputs computes exact half-up value with Decimal-like precision', () => {
  const simple = parseUnitsNavInputs('10.5', '123.4567');
  assert.equal(simple.status, 'ok');
  assert.equal(simple.preview.units, '10.5');
  assert.equal(simple.preview.navPaise, '12345.67');
  // 10.5 × 123.4567 = 1296.29535 rupees -> 129629.535 paise -> 129630 paise.
  assert.equal(simple.preview.valuePaise, 129630n);
  assert.equal(formatInrBig(simple.preview.valuePaise), '₹1,296.30');

  // 1 unit × ₹0.005 = 0.5 paise -> half-up to 1 paisa.
  const half = parseUnitsNavInputs('1', '0.005');
  assert.equal(half.status, 'ok');
  assert.equal(half.preview.navPaise, '0.5');
  assert.equal(half.preview.valuePaise, 1n);
  assert.equal(computeUnitsNavValuePaise(1_000_000n, 5_000n), 1n);
  assert.equal(computeUnitsNavValuePaise(1_000_000n, 4_999n), 0n);
});

test('parseUnitsNavInputs enforces pair rules, positive bounds and precision', () => {
  assert.deepEqual(parseUnitsNavInputs('', '  '), { status: 'empty' });
  assert.equal(parseUnitsNavInputs('10', '').status, 'error');
  assert.equal(parseUnitsNavInputs('', '100').status, 'error');
  assert.equal(parseUnitsNavInputs('0', '100').status, 'error');
  assert.equal(parseUnitsNavInputs('1', '0').status, 'error');
  assert.equal(parseUnitsNavInputs('1.1234567', '100').status, 'error');
  assert.equal(parseUnitsNavInputs('1', '100.1234567').status, 'error');
  // Values below half a paisa round to 0 and are rejected.
  assert.equal(parseUnitsNavInputs('1', '0.000001').status, 'error');
  assert.equal(parseUnitsNavInputs('1', '0.00001').status, 'error');
  assert.equal(parseUnitsNavInputs('-1', '100').status, 'error');
  assert.equal(parseUnitsNavInputs('1000000000001', '1').status, 'error');
  assert.equal(parseUnitsNavInputs('1', '1000000000001').status, 'error');
  assert.equal(parseUnitsNavInputs('₹1,000.50', '1').status, 'error');
});

test('parseUnitsNavInputs accepts comma grouping and canonicalizes values', () => {
  const result = parseUnitsNavInputs(' 1,000.500000 ', '₹1,23,45.6789');
  assert.equal(result.status, 'ok');
  assert.equal(result.preview.units, '1000.5');
  assert.equal(result.preview.navPaise, '1234567.89');
  // 1000.5 × 12345.6789 rupees? nav_paise = 1234567.89 paise/unit (₹12345.6789/unit).
  assert.equal(result.preview.valuePaise, 1_235_185_174n);
});

test('stored nav_paise formatting converts to rupees and editable inputs', () => {
  assert.equal(formatNavPaiseRupees('12345.67'), '₹123.4567');
  assert.equal(formatNavPaiseRupees('10000'), '₹100');
  assert.equal(formatNavPaiseRupees('0.5'), '₹0.005');
  assert.equal(formatNavPaiseRupees(null), '—');
  assert.equal(navPaiseToRupeesInput('12345.67'), '123.4567');
  assert.equal(navPaiseToRupeesInput('0.5'), '0.005');
  assert.equal(navPaiseToRupeesInput(null), '');
  assert.equal(unitsToInput('10.500000'), '10.5');
  assert.equal(formatInrBig(9223372036854775807n), '₹92,23,37,20,36,85,47,758.07');
});


test('shared Python/Node units×NAV boundary vectors match exact BigInt parity', () => {
  const fixtureUrl = new URL('../../../tests/fixtures/units_nav_vectors.json', import.meta.url);
  const vectors = JSON.parse(readFileSync(fixtureUrl, 'utf8'));
  assert.ok(vectors.length > 0);
  for (const vector of vectors) {
    const parsed = parseUnitsNavInputs(vector.units_input, vector.nav_rupees_input);
    assert.equal(parsed.status, 'ok', vector.name);
    assert.equal(parsed.preview.units, vector.expected_units, vector.name);
    assert.equal(parsed.preview.navPaise, vector.expected_nav_paise, vector.name);
    assert.equal(
      parsed.preview.valuePaise,
      BigInt(vector.expected_value_paise),
      vector.name,
    );
  }
  const high = parseUnitsNavInputs('9223364999.999999', '10000000.000001');
  assert.equal(high.status, 'ok');
  assert.equal(high.preview.valuePaise, 9223365000000921336n);
  assert.equal(formatInrBig(high.preview.valuePaise), '₹92,23,36,50,00,00,09,213.36');
});
