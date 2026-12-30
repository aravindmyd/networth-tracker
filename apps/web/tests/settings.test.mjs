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
import {
  CSV_COLUMNS,
  CSV_IMPORT_MODULES,
  CSV_MODULES,
  CSV_REQUIRED_COLUMNS,
} from '../src/importExportModules.ts';

test('settings overview keeps every settings area deep-linkable and grouped', () => {
  const ids = SETTINGS_SECTIONS.map((section) => section.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.deepEqual(
    [...ids].sort(),
    [
      'agent',
      'app-updates',
      'appearance',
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
    ['household', 'categories-data', 'account-security', 'app'],
  );
  assert.deepEqual(
    SETTINGS_GROUPS.map((group) => group.label),
    ['Household', 'Categories & data', 'Account & security', 'App & updates'],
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
  assert.equal(settingsSectionById('app-updates')?.label, 'App updates');
  assert.equal(settingsSectionById('app-updates')?.action, 'Check for updates');
  assert.equal(settingsSectionById('missing'), undefined);
  assert.equal(settingsSectionById(''), undefined);
  assert.ok(settingsSectionsByGroup('household').some((s) => s.id === 'owners'));
  assert.ok(settingsSectionsByGroup('categories-data').some((s) => s.id === 'import-export'));
  assert.ok(settingsSectionsByGroup('account-security').some((s) => s.id === 'change-password'));
  assert.deepEqual(
    settingsSectionsByGroup('household').map((section) => section.label),
    [
      'Household details',
      'Family members',
      'Custom views',
      'Monthly income',
    ],
  );
  assert.deepEqual(
    settingsSectionsByGroup('categories-data').map((section) => section.label),
    [
      'Expense categories',
      'Metal rates',
      'Import & export',
    ],
  );
  assert.deepEqual(
    settingsSectionsByGroup('account-security').map((section) => section.label),
    [
      'Members & access',
      'Sessions',
      'Change password',
      'Agent access',
    ],
  );
  assert.deepEqual(
    settingsSectionsByGroup('app').map((section) => section.label),
    ['Appearance', 'App updates', 'Install app'],
  );
  assert.equal(DEFAULT_SETTINGS_SECTION_ID, 'household');
  assert.equal(resolveSettingsSectionId(''), 'household');
  assert.equal(resolveSettingsSectionId('#views'), 'views');
  assert.equal(resolveSettingsSectionId('owners'), 'owners');
  assert.equal(resolveSettingsSectionId('#unknown'), 'household');
  assert.equal(resolveSettingsSectionId('#appearance'), 'appearance');
  assert.equal(resolveSettingsSectionId('#pwa-install'), 'pwa-install');
  assert.equal(resolveSettingsSectionId('#app-updates'), 'app-updates');
  assert.equal(resolveSettingsSectionId('#expense-categories'), 'expense-categories');
  assert.equal(settingsSectionById('appearance')?.label, 'Appearance');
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
  assert.deepEqual(
    filterSettingsSections('server version').map((section) => section.id),
    ['app-updates'],
  );
  assert.deepEqual(
    filterSettingsSections('theme').map((section) => section.id),
    ['appearance'],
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

test('CSV tools list every supported export and import module with matching columns', () => {
  assert.deepEqual(
    CSV_MODULES.map((option) => option.value),
    [
      'assets',
      'valuations',
      'loans',
      'loan_payments',
      'insurance',
      'premiums',
      'income',
      'expenses',
      'credit_cards',
      'credit_card_bills',
      'business_transactions',
      'investment_transactions',
      'snapshots',
      'owners',
      'custom_views',
      'goals',
    ],
  );
  assert.deepEqual(
    CSV_IMPORT_MODULES.map((option) => option.value),
    [
      'assets',
      'valuations',
      'loans',
      'loan_payments',
      'insurance',
      'premiums',
      'income',
      'owners',
      'expenses',
      'credit_cards',
      'credit_card_bills',
      'goals',
      'business_transactions',
      'investment_transactions',
      'snapshots',
      'custom_views',
    ],
  );
  assert.deepEqual(CSV_COLUMNS.expenses, [
    'on',
    'label',
    'amount_paise',
    'category',
    'owner',
    'payment_method',
    'asset_name',
    'credit_card_name',
    'note',
    'external_ref',
  ]);
  assert.deepEqual(CSV_COLUMNS.credit_cards, [
    'name',
    'issuer',
    'last4',
    'owner',
    'credit_limit_paise',
    'statement_day',
    'due_day',
    'annual_fee_paise',
    'fee_waiver_spend_paise',
    'fee_renewal_month',
    'notes',
    'status',
  ]);
  assert.deepEqual(CSV_COLUMNS.credit_card_bills, [
    'card_name',
    'billing_month',
    'statement_date',
    'due_date',
    'statement_amount_paise',
    'paid_amount_paise',
    'paid_on',
    'paid_via_app',
    'note',
  ]);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.expenses, ['on', 'label', 'amount_paise']);
  assert.deepEqual(CSV_COLUMNS.goals, [
    'name',
    'target_amount_paise',
    'target_date',
    'owner',
    'status',
    'notes',
    'sort_order',
    'links',
  ]);
  assert.deepEqual(CSV_COLUMNS.business_transactions, [
    'asset_name',
    'kind',
    'owner',
    'on',
    'amount_paise',
    'reinvested_paise',
    'note',
  ]);
  assert.deepEqual(CSV_COLUMNS.investment_transactions, [
    'asset_name',
    'kind',
    'on',
    'amount_paise',
    'units',
    'nav_paise',
    'note',
  ]);
  assert.deepEqual(CSV_COLUMNS.snapshots, [
    'month',
    'source',
    'assets_paise',
    'liabilities_paise',
    'net_worth_paise',
    'invested_paise',
    'note',
    'locked',
  ]);
  assert.deepEqual(CSV_COLUMNS.custom_views, ['name', 'members']);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.goals, ['name', 'target_amount_paise']);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.business_transactions, [
    'asset_name',
    'kind',
    'amount_paise',
  ]);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.investment_transactions, [
    'asset_name',
    'kind',
    'amount_paise',
  ]);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.snapshots, [
    'month',
    'assets_paise',
    'liabilities_paise',
  ]);
  assert.deepEqual(CSV_REQUIRED_COLUMNS.custom_views, ['name', 'members']);
  const billsHint = CSV_IMPORT_MODULES.find((option) => option.value === 'credit_card_bills').hint;
  assert.match(billsHint, /existing bill is a row error/);
  assert.doesNotMatch(billsHint, /are not changed/);
  const goalsHint = CSV_IMPORT_MODULES.find((option) => option.value === 'goals').hint;
  assert.match(goalsHint, /case-insensitive name are updated in place/);
  assert.match(goalsHint, /links replaced/);
  const snapshotHint = CSV_IMPORT_MODULES.find((option) => option.value === 'snapshots').hint;
  assert.match(snapshotHint, /locked months are skipped with a warning/);
  assert.match(snapshotHint, /duplicate months in the file are row errors/);
  const viewHint = CSV_IMPORT_MODULES.find((option) => option.value === 'custom_views').hint;
  assert.match(viewHint, /Existing views with the same name are skipped/);
  for (const option of CSV_IMPORT_MODULES) {
    assert.ok(CSV_COLUMNS[option.value].length > 0, option.value);
    assert.ok(option.hint.includes('Required'), option.value);
    for (const required of CSV_REQUIRED_COLUMNS[option.value]) {
      assert.ok(CSV_COLUMNS[option.value].includes(required), `${option.value}:${required}`);
    }
  }
});
