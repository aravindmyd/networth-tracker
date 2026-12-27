import test from 'node:test';
import assert from 'node:assert/strict';
import {
  orderRowMenuActions,
  tableColumnClass,
  XIRR_HEADER_LABEL,
  XIRR_HEADER_TITLE,
} from '../src/tableLayout.ts';

test('table column alignment maps numeric and action columns consistently', () => {
  assert.equal(tableColumnClass('text'), '');
  assert.equal(tableColumnClass('num'), 'num');
  assert.equal(tableColumnClass('actions'), 'cell-action');
});

test('row menu actions keep non-danger order and move danger items last', () => {
  const actions = [
    { label: 'View details' },
    { label: 'Delete policy', danger: true },
    { label: 'Edit policy' },
    { label: 'Archive asset', danger: true },
    { label: 'Documents' },
  ];
  assert.deepEqual(
    orderRowMenuActions(actions).map((action) => action.label),
    ['View details', 'Edit policy', 'Documents', 'Delete policy', 'Archive asset'],
  );
  assert.deepEqual(
    actions.map((action) => action.label),
    ['View details', 'Delete policy', 'Edit policy', 'Archive asset', 'Documents'],
    'does not mutate the input array',
  );
  assert.deepEqual(orderRowMenuActions([]), []);
});

test('XIRR header label is concise and keeps the full annualised description', () => {
  assert.equal(XIRR_HEADER_LABEL, 'Return (XIRR)');
  assert.equal(XIRR_HEADER_TITLE, 'Annualised return (XIRR)');
  assert.ok(!XIRR_HEADER_LABEL.includes('\n'));
});
