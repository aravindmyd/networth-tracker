import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fieldErrorCount,
  fieldErrorId,
  firstInvalidField,
  focusInvalidField,
  hasFieldErrors,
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

test('hasFieldErrors reports whether any non-empty field error exists', () => {
  assert.equal(hasFieldErrors({ name: 'Required' }), true);
  assert.equal(hasFieldErrors({ name: 'Required', amount: '' }), true);
  assert.equal(hasFieldErrors({ name: '', amount: undefined }), false);
  assert.equal(hasFieldErrors({}), false);
});

test('focusInvalidField focuses and scrolls the first invalid control', () => {
  const calls = [];
  const elements = {
    'field-name': {
      focus: () => calls.push('focus:name'),
      scrollIntoView: (options) => calls.push(['scroll:name', options]),
    },
    'field-amount': {
      focus: () => calls.push('focus:amount'),
      scrollIntoView: (options) => calls.push(['scroll:amount', options]),
    },
    'field-date': {
      focus: () => calls.push('focus:date'),
      scrollIntoView: (options) => calls.push(['scroll:date', options]),
    },
  };
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'document');
  Object.defineProperty(globalThis, 'document', {
    configurable: true,
    writable: true,
    value: { getElementById: (id) => elements[id] ?? null },
  });
  try {
    const focused = focusInvalidField(
      { date: 'Pick a date.', amount: 'Enter an amount.', name: undefined },
      order,
      { name: 'field-name', amount: 'field-amount', date: 'field-date' },
    );
    assert.equal(focused, 'amount');
    assert.deepEqual(calls, [
      'focus:amount',
      ['scroll:amount', { block: 'nearest', inline: 'nearest' }],
    ]);
    assert.equal(
      focusInvalidField({}, order, { name: 'field-name', amount: 'field-amount', date: 'field-date' }),
      null,
    );
    assert.equal(calls.length, 2);
  } finally {
    if (descriptor) Object.defineProperty(globalThis, 'document', descriptor);
    else delete globalThis.document;
  }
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
