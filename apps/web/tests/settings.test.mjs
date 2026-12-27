import test from 'node:test';
import assert from 'node:assert/strict';
import {
  SETTINGS_GROUPS,
  SETTINGS_SECTIONS,
  settingsSectionById,
  settingsSectionsByGroup,
} from '../src/settingsSections.ts';
import {
  BACKUP_CHOICES,
  TRANSFER_TABS,
  backupChoiceById,
} from '../src/backupOptions.ts';

test('settings overview keeps every settings area deep-linkable and grouped', () => {
  const ids = SETTINGS_SECTIONS.map((section) => section.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.deepEqual(
    [...ids].sort(),
    [
      'agent',
      'change-password',
      'household',
      'import-export',
      'income',
      'members',
      'metal-rates',
      'owners',
      'sessions',
      'views',
    ],
  );
  assert.deepEqual(
    SETTINGS_GROUPS.map((group) => group.id),
    ['household-data', 'account-security'],
  );
  for (const section of SETTINGS_SECTIONS) {
    assert.ok(section.label.length > 0, section.id);
    assert.ok(section.summary.length > 0, section.id);
    assert.ok(section.action.length > 0, section.id);
    assert.ok(SETTINGS_GROUPS.some((group) => group.id === section.group), section.id);
  }
  assert.equal(settingsSectionById('owners')?.label, 'Family members');
  assert.equal(settingsSectionById('import-export')?.label, 'Import & export');
  assert.equal(settingsSectionById('missing'), undefined);
  assert.equal(settingsSectionById(''), undefined);
  assert.ok(settingsSectionsByGroup('household-data').some((s) => s.id === 'import-export'));
  assert.ok(settingsSectionsByGroup('account-security').some((s) => s.id === 'change-password'));
});

test('backup workspace offers clear full and JSON export choices', () => {
  assert.deepEqual(
    TRANSFER_TABS.map((tab) => tab.id),
    ['backup', 'restore', 'csv'],
  );
  assert.deepEqual(
    BACKUP_CHOICES.map((choice) => choice.id),
    ['full', 'json'],
  );
  const full = backupChoiceById('full');
  const json = backupChoiceById('json');
  assert.match(full.title, /Full backup \(with images & documents\)/);
  assert.ok(full.includes.some((item) => /images/i.test(item)));
  assert.ok(full.includes.some((item) => /documents/i.test(item)));
  assert.equal(full.action, 'Download full backup');
  assert.match(json.title, /JSON backup \(no media\)/);
  assert.ok(json.excludes.some((item) => /images/i.test(item)));
  assert.ok(json.excludes.some((item) => /document/i.test(item)));
  assert.equal(json.action, 'Download JSON backup');
  for (const choice of BACKUP_CHOICES) {
    assert.ok(choice.summary.length > 0, choice.id);
    assert.ok(choice.badge.length > 0, choice.id);
  }
});
