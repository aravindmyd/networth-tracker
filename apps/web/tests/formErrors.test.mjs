import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fieldErrorCount,
  fieldErrorId,
  firstInvalidField,
  invalidFieldProps,
} from '../src/formErrors.ts';

const order = ['name', 'amount', 'date'];

test('firstInvalidField follows the visible field order rather than object key order', () => {
  const errors = { date: 'Pick a date.', amount: 'Enter an amount.', name: undefined };
  assert.equal(firstInvalidField(errors, order), 'amount');
  assert.equal(firstInvalidField({ date: 'Pick a date.' }, order), 'date');
  assert.equal(firstInvalidField({}, order), null);
  assert.equal(firstInvalidField({ name: '' }, order), null);
});

test('fieldErrorCount ignores empty messages', () => {
  assert.equal(fieldErrorCount({ name: 'Required', amount: '', date: undefined }), 1);
  assert.equal(fieldErrorCount({ name: 'Required', amount: 'Too small' }), 2);
  assert.equal(fieldErrorCount({}), 0);
});

test('invalidFieldProps wires aria-invalid and the Field error id only when there is an error', () => {
  assert.deepEqual(invalidFieldProps('asset-name', null), {});
  assert.deepEqual(invalidFieldProps('asset-name', ''), {});
  assert.deepEqual(invalidFieldProps('asset-name', 'Enter a name.'), {
    'aria-invalid': true,
    'aria-describedby': 'asset-name-error',
  });
  assert.equal(fieldErrorId('asset-name'), 'asset-name-error');
});
