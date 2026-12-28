import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_SETTINGS_SECTION_ID,
  filterSettingsSections,
  resolveSettingsSectionId,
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
      'expense-categories',
      'household',
      'import-export',
      'income',
      'members',
      'metal-rates',
      'owners',
      'pwa-install',
      'sessions',
      'views',
    ],
  );
  assert.deepEqual(
    SETTINGS_GROUPS.map((group) => group.id),
    ['household-data', 'account-security', 'app'],
  );
  for (const section of SETTINGS_SECTIONS) {
    assert.ok(section.label.length > 0, section.id);
    assert.ok(section.summary.length > 0, section.id);
    assert.ok(section.action.length > 0, section.id);
    assert.ok(SETTINGS_GROUPS.some((group) => group.id === section.group), section.id);
  }
  assert.equal(settingsSectionById('owners')?.label, 'Family members');
  assert.equal(settingsSectionById('import-export')?.label, 'Import & export');
  assert.equal(settingsSectionById('pwa-install')?.label, 'Install app');
  assert.equal(settingsSectionById('missing'), undefined);
  assert.equal(settingsSectionById(''), undefined);
  assert.ok(settingsSectionsByGroup('household-data').some((s) => s.id === 'import-export'));
  assert.ok(settingsSectionsByGroup('account-security').some((s) => s.id === 'change-password'));
  assert.deepEqual(
    settingsSectionsByGroup('app').map((section) => section.label),
    ['Install app'],
  );
  assert.deepEqual(
    settingsSectionsByGroup('household-data').map((section) => section.label),
    [
      'Family members',
      'Custom views',
      'Monthly income',
      'Expense categories',
      'Metal rates',
      'Import & export',
    ],
  );
  assert.deepEqual(
    settingsSectionsByGroup('account-security').map((section) => section.label),
    [
      'Household details',
      'Members & access',
      'Sessions',
      'Change password',
      'Agent access',
    ],
  );
  assert.equal(DEFAULT_SETTINGS_SECTION_ID, 'household');
  assert.equal(resolveSettingsSectionId(''), 'household');
  assert.equal(resolveSettingsSectionId('#views'), 'views');
  assert.equal(resolveSettingsSectionId('owners'), 'owners');
  assert.equal(resolveSettingsSectionId('#unknown'), 'household');
  assert.equal(resolveSettingsSectionId('#pwa-install'), 'pwa-install');
  assert.equal(resolveSettingsSectionId('#expense-categories'), 'expense-categories');
  assert.equal(settingsSectionById('expense-categories')?.label, 'Expense categories');
});

test('settings search filters sections by label, summary, action and group', () => {
  assert.equal(filterSettingsSections('').length, SETTINGS_SECTIONS.length);
  assert.equal(filterSettingsSections('   ').length, SETTINGS_SECTIONS.length);
  assert.deepEqual(
    filterSettingsSections('metal').map((section) => section.id),
    ['metal-rates'],
  );
  assert.deepEqual(
    filterSettingsSections('PASSWORD').map((section) => section.id),
    ['change-password'],
  );
  assert.deepEqual(
    filterSettingsSections('backup').map((section) => section.id),
    ['import-export'],
  );
  assert.deepEqual(
    filterSettingsSections('Update income').map((section) => section.id),
    ['income'],
  );
  assert.ok(
    filterSettingsSections('account security').some((section) => section.id === 'sessions'),
  );
  assert.deepEqual(filterSettingsSections('no such setting'), []);
  assert.deepEqual(
    filterSettingsSections('install').map((section) => section.id),
    ['pwa-install'],
  );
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
