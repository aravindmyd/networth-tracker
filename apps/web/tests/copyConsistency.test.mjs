import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ACTION_LABELS,
  addActionLabel,
  archiveTitle,
  deletePermanentlyActionLabel,
  deletePermanentlyTitle,
  removeActionLabel,
  removeThisTitle,
  removeTitle,
} from '../src/copy.ts';
import { formatDate, formatShortDate, relativeDueLabel } from '../src/format.ts';

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');

test('shared action labels follow the documented verb rules', () => {
  assert.equal(ACTION_LABELS.add, 'Add');
  assert.equal(ACTION_LABELS.saveChanges, 'Save changes');
  assert.equal(ACTION_LABELS.remove, 'Remove');
  assert.equal(ACTION_LABELS.delete, 'Delete');
  assert.equal(ACTION_LABELS.archive, 'Archive');
  assert.equal(addActionLabel('asset'), 'Add asset');
  assert.equal(addActionLabel('loan'), 'Add loan');
  assert.equal(addActionLabel('policy'), 'Add policy');
  assert.equal(removeActionLabel('view'), 'Remove view');
  assert.equal(deletePermanentlyActionLabel('loan'), 'Delete loan permanently');
  assert.equal(deletePermanentlyTitle('Home Loan'), 'Delete Home Loan permanently?');
  assert.equal(removeTitle('view “Household”'), 'Remove view “Household”?');
  assert.equal(removeThisTitle('transaction'), 'Remove this transaction?');
  assert.equal(archiveTitle('Home'), 'Archive Home?');
  assert.doesNotMatch(source('../src/copy.ts'), /[\u2013\u2014]/);
});

test('dates and relative due labels use the shared format helpers', () => {
  assert.equal(formatShortDate('2027-01-29'), '29 Jan 2027');
  assert.equal(formatDate('2027-01-29'), '29/01/2027');
  assert.equal(relativeDueLabel(-5), 'Overdue by 5 days');
  assert.equal(relativeDueLabel(-1), 'Overdue by 1 day');
  assert.equal(relativeDueLabel(0), 'Due today');
  assert.equal(relativeDueLabel(1), 'Due tomorrow');
  assert.equal(relativeDueLabel(14), 'Due in 14 days');

  const upcoming = source('../src/upcoming.ts');
  const reminders = source('../src/components/Reminders.tsx');
  const insurance = source('../src/pages/Insurance.tsx');
  for (const file of [upcoming, reminders, insurance]) {
    assert.match(file, /relativeDueLabel/);
  }
});

test('destructive confirmations use ConfirmPanel instead of ad-hoc patterns', () => {
  const surfaces = [
    '../src/pages/AssetDetail.tsx',
    '../src/pages/BusinessDetail.tsx',
    '../src/pages/Insurance.tsx',
    '../src/pages/LoanDetail.tsx',
    '../src/pages/Settings.tsx',
    '../src/components/AgentAccess.tsx',
    '../src/components/DocumentsPanel.tsx',
    '../src/components/MembersAccess.tsx',
  ];
  for (const path of surfaces) {
    assert.match(source(path), /ConfirmPanel/, `${path} should use ConfirmPanel`);
  }
  assert.doesNotMatch(source('../src/pages/BusinessDetail.tsx'), /<Sheet open title="Remove transaction\?"/);
  assert.doesNotMatch(source('../src/pages/Settings.tsx'), /className="panel session-confirm"/);
  assert.doesNotMatch(source('../src/components/AgentAccess.tsx'), /className="agent-confirm"/);
  assert.doesNotMatch(source('../src/components/MembersAccess.tsx'), /className="agent-confirm"/);
  assert.doesNotMatch(source('../src/components/DocumentsPanel.tsx'), /className="document-confirm"\s+role="group"/);
  assert.doesNotMatch(source('../src/theme.css'), /\.agent-confirm\b/);
  assert.doesNotMatch(source('../src/pages/AssetDetail.tsx'), /className="confirm-box monthly-confirm"/);
});

test('copy sweep removes mixed buttons, headings and premium labels', () => {
  const files = [
    '../src/pages/Settings.tsx',
    '../src/pages/BusinessDetail.tsx',
    '../src/pages/Insurance.tsx',
    '../src/pages/Assets.tsx',
    '../src/pages/Businesses.tsx',
    '../src/pages/AssetDetail.tsx',
    '../src/components/AssetImages.tsx',
    '../src/components/DocumentsPanel.tsx',
    '../src/detailSections.ts',
  ];
  const combined = files.map(source).join('\n');
  for (const forbidden of [
    'Edit Business',
    'Update view',
    'Add a view',
    'Save entry',
    'Add a ledger entry',
    'Record premium paid',
    'Open business',
    '>Add a business<',
  ]) {
    assert.ok(!combined.includes(forbidden), `stale copy still present: ${forbidden}`);
  }
  assert.match(source('../src/pages/Settings.tsx'), /Save changes/);
  assert.match(source('../src/pages/Businesses.tsx'), />\s*Add business\s*</);
  assert.match(source('../src/pages/Insurance.tsx'), /Mark premium paid/);
});
