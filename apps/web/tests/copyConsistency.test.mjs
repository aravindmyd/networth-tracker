import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  addActionLabel,
  archiveTitle,
  deletePermanentlyActionLabel,
  deletePermanentlyTitle,
  removeActionLabel,
  removeThisTitle,
  removeTitle,
} from '../src/copy.ts';
import { formatDate, formatShortDate, relativeDueLabel } from '../src/format.ts';

const source = (relativePath) =>
  readFileSync(new URL(relativePath, import.meta.url), 'utf8');

const repoRoot = fileURLToPath(new URL('../../../', import.meta.url));
const webRoot = path.join(repoRoot, 'apps', 'web');

function collectFiles(dir, extensions) {
  const files = [];
  for (const entry of readdirSync(dir)) {
    if (entry === 'generated' || entry === 'node_modules' || entry === 'dist') continue;
    const full = path.join(dir, entry);
    if (statSync(full).isDirectory()) {
      files.push(...collectFiles(full, extensions));
    } else if (extensions.some((extension) => entry.endsWith(extension))) {
      files.push(full);
    }
  }
  return files;
}

test('confirmation and action helpers format the standard labels', () => {
  assert.equal(addActionLabel('asset'), 'Add asset');
  assert.equal(addActionLabel('ledger entry'), 'Add ledger entry');
  assert.equal(removeActionLabel('view'), 'Remove view');
  assert.equal(deletePermanentlyActionLabel('loan'), 'Delete loan permanently');
  assert.equal(deletePermanentlyTitle('Home Loan'), 'Delete Home Loan permanently?');
  assert.equal(removeTitle('view “Household”'), 'Remove view “Household”?');
  assert.equal(removeThisTitle('transaction'), 'Remove this transaction?');
  assert.equal(archiveTitle('Home'), 'Archive Home?');
  assert.doesNotMatch(source('../src/copy.ts'), /[\u2013\u2014]/);
});

test('dates and relative due labels follow the documented format rules', () => {
  assert.equal(formatShortDate('2027-01-29'), '29 Jan 2027');
  assert.equal(formatShortDate('2027-01-04'), '4 Jan 2027');
  assert.equal(formatDate('2027-01-29'), '29/01/2027');
  assert.equal(formatDate('2027-01-29T06:00:00Z'), '29/01/2027');
  assert.equal(relativeDueLabel(-12), 'Overdue by 12 days');
  assert.equal(relativeDueLabel(-1), 'Overdue by 1 day');
  assert.equal(relativeDueLabel(0), 'Due today');
  assert.equal(relativeDueLabel(1), 'Due tomorrow');
  assert.equal(relativeDueLabel(2), 'Due in 2 days');
  assert.equal(relativeDueLabel(14), 'Due in 14 days');
  assert.equal(relativeDueLabel(31), 'Due in 31 days');

  const upcoming = source('../src/upcoming.ts');
  const reminders = source('../src/components/Reminders.tsx');
  const insurancePage = source('../src/pages/Insurance.tsx');
  assert.match(upcoming, /relativeDueLabel/);
  assert.match(reminders, /relativeDueLabel/);
  assert.match(insurancePage, /policyDueStatus/);
});

test('source guards date helpers in table cells and activity timestamps', () => {
  const files = collectFiles(path.join(webRoot, 'src'), ['.tsx', '.ts']);
  for (const file of files) {
    const content = readFileSync(file, 'utf8');
    const matches = content.match(/<td\b[^>]*>\s*\{[^{}\n]*formatDate\(/g);
    assert.equal(
      matches,
      null,
      `${path.relative(repoRoot, file)} uses formatDate inside a table cell; use formatShortDate`,
    );
  }
  const activity = source('../src/components/ActivityFeed.tsx');
  assert.match(activity, /formatDateTime\(item\.occurred_at\)/);
  assert.doesNotMatch(activity, /\bformatDate\(/);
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
  for (const relativePath of surfaces) {
    assert.match(source(relativePath), /ConfirmPanel/, `${relativePath} should use ConfirmPanel`);
  }
  assert.doesNotMatch(source('../src/pages/BusinessDetail.tsx'), /<Sheet open title="Remove transaction\?"/);
  assert.doesNotMatch(source('../src/pages/Settings.tsx'), /className="panel session-confirm"/);
  assert.doesNotMatch(source('../src/components/AgentAccess.tsx'), /className="agent-confirm"/);
  assert.doesNotMatch(source('../src/components/MembersAccess.tsx'), /className="agent-confirm"/);
  assert.doesNotMatch(source('../src/components/DocumentsPanel.tsx'), /className="document-confirm"\s+role="group"/);
  assert.doesNotMatch(source('../src/theme.css'), /\.agent-confirm\b/);
  assert.doesNotMatch(source('../src/theme.css'), /\.confirm-box\b|\.monthly-confirm\b/);
  assert.doesNotMatch(source('../src/styles.css'), /\.confirm-box\b|\.monthly-confirm\b/);
  assert.match(source('../src/components/ConfirmPanel.tsx'), /event\.stopPropagation\(\)/);
  assert.match(source('../src/components/ConfirmPanel.tsx'), /event\.defaultPrevented/);
  assert.match(source('../src/components/ui.tsx'), /if \(event\.defaultPrevented\) return;/);
});

test('forbidden stale copy stays out of source and docs', () => {
  const forbidden = [
    'Edit Business',
    'Add a view',
    'Update view',
    'Save entry',
    'Add a ledger entry',
    'Owner/Share',
    'Owner 1',
    'Remove owner',
    'Add owner',
    'Open business',
  ];
  const files = [
    ...collectFiles(path.join(webRoot, 'src'), ['.tsx', '.ts']),
    ...collectFiles(path.join(repoRoot, 'docs'), ['.md']),
  ];
  for (const file of files) {
    const content = readFileSync(file, 'utf8');
    for (const phrase of forbidden) {
      assert.ok(
        !content.includes(phrase),
        `${path.relative(repoRoot, file)} still contains stale copy: ${phrase}`,
      );
    }
  }
  assert.match(source('../src/pages/Settings.tsx'), /Save changes/);
  assert.match(source('../src/pages/Businesses.tsx'), />\s*Add business\s*</);
  assert.doesNotMatch(source('../src/pages/Businesses.tsx'), /Add a business\s*<\/button>/);
  assert.match(source('../../../docs/DESIGN_GUIDE.md'), /formatShortDate/);
});
