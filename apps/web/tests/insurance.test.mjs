import test from 'node:test';
import assert from 'node:assert/strict';
import {
  annualPremium,
  filterPolicies,
  groupRenewalReminders,
  matchesPolicyCategory,
  matchesPolicySearch,
  matchesPolicyStatus,
  policyDueStatus,
  renewalGroupForDays,
} from '../src/insurance.ts';
import {
  frequencyLabel,
  loanTypeLabel,
  policyCategoryLabel,
  roleLabel,
  sourceLabel,
} from '../src/labels.ts';

const basePolicies = [
  {
    id: 1,
    name: 'Term Life Cover',
    category: 'life',
    status: 'active',
    owner: 'Asha',
    insurer: 'LIC',
    policy_no: 'LIC-1001',
    covered: 'Asha',
    premium_paise: 2800000,
    frequency: 'annual',
    next_due_on: '2026-12-20',
  },
  {
    id: 2,
    name: 'Family Floater',
    category: 'health',
    status: 'active',
    owner: 'Vikram',
    insurer: 'HDFC Ergo',
    policy_no: 'HL-2002',
    covered: 'Asha & Vikram',
    premium_paise: 500000,
    frequency: 'quarterly',
    next_due_on: '2026-12-30',
  },
  {
    id: 3,
    name: 'Car Comprehensive',
    category: 'vehicle',
    status: 'active',
    owner: 'Asha',
    insurer: 'ICICI Lombard',
    policy_no: 'VH-3003',
    covered: 'Honda City',
    premium_paise: 1500000,
    frequency: 'annual',
    next_due_on: '2027-01-20',
  },
  {
    id: 4,
    name: 'Personal Accident',
    category: 'other',
    status: 'active',
    owner: 'Meera',
    insurer: 'Star Health',
    policy_no: 'PA-4004',
    covered: 'Meera',
    premium_paise: 300000,
    frequency: 'annual',
    next_due_on: '2027-05-01',
  },
  {
    id: 5,
    name: 'Legacy Endowment',
    category: 'life',
    status: 'active',
    owner: null,
    insurer: 'LIC',
    policy_no: null,
    covered: null,
    premium_paise: 1000000,
    frequency: 'half_yearly',
    next_due_on: null,
  },
  {
    id: 6,
    name: 'Old Bike Cover',
    category: 'vehicle',
    status: 'lapsed',
    owner: 'Vikram',
    insurer: 'Bajaj Allianz',
    policy_no: 'VH-6006',
    covered: 'Scooter',
    premium_paise: 200000,
    frequency: 'annual',
    next_due_on: '2026-12-01',
  },
];

const fakeDaysMap = new Map([
  ['2026-12-01', -26],
  ['2026-12-20', -7],
  ['2026-12-30', 3],
  ['2027-01-20', 24],
  ['2027-05-01', 125],
]);

const getDays = (iso) => fakeDaysMap.get(iso) ?? null;

test('annualPremium multiplies by payment frequency and rounds multi-year paise', () => {
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'annual' }), 1000);
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'monthly' }), 12000);
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'quarterly' }), 4000);
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'half_yearly' }), 2000);
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'semi_annual' }), 2000);
  assert.equal(annualPremium({ premium_paise: 1000, frequency: 'yearly' }), 1000);
  assert.equal(annualPremium({ premium_paise: 2000000, frequency: 'biennial' }), 1000000);
  assert.equal(annualPremium({ premium_paise: 1001, frequency: 'biennial' }), 501);
  assert.equal(annualPremium({ premium_paise: 3000000, frequency: 'triennial' }), 1000000);
  assert.equal(annualPremium({ premium_paise: 10000, frequency: 'triennial' }), 3333);
  assert.equal(annualPremium({ premium_paise: 20000, frequency: 'triennial' }), 6667);
  assert.equal(Number.isInteger(annualPremium({ premium_paise: 10000, frequency: 'triennial' })), true);
});

test('frequencyLabel formats biennial and triennial cleanly', () => {
  assert.equal(frequencyLabel('biennial'), 'Every 2 years');
  assert.equal(frequencyLabel('triennial'), 'Every 3 years');
  assert.equal(frequencyLabel('annual'), 'Annual');
});

test('policyDueStatus uses shared due wording with consistent tones', () => {
  assert.deepEqual(policyDueStatus(null), { text: '', tone: 'normal' });
  assert.deepEqual(policyDueStatus(-5), { text: 'Overdue by 5 days', tone: 'overdue' });
  assert.deepEqual(policyDueStatus(-1), { text: 'Overdue by 1 day', tone: 'overdue' });
  assert.deepEqual(policyDueStatus(0), { text: 'Due today', tone: 'overdue' });
  assert.deepEqual(policyDueStatus(1), { text: 'Due tomorrow', tone: 'soon' });
  assert.deepEqual(policyDueStatus(30), { text: 'Due in 30 days', tone: 'soon' });
  assert.deepEqual(policyDueStatus(31), { text: 'Due in 31 days', tone: 'normal' });
});

test('renewalGroupForDays matches Dashboard Coming up buckets', () => {
  assert.equal(renewalGroupForDays(-1), 'Overdue');
  assert.equal(renewalGroupForDays(0), 'Next 7 days');
  assert.equal(renewalGroupForDays(7), 'Next 7 days');
  assert.equal(renewalGroupForDays(8), 'Next 30 days');
  assert.equal(renewalGroupForDays(30), 'Next 30 days');
  assert.equal(renewalGroupForDays(31), null);
  assert.equal(renewalGroupForDays(null), null);
});

test('matchesPolicySearch filters by name, insurer, policy number, covered and family member', () => {
  const life = basePolicies[0];
  const car = basePolicies[2];
  assert.equal(matchesPolicySearch(life, ''), true);
  assert.equal(matchesPolicySearch(life, '  term '), true);
  assert.equal(matchesPolicySearch(life, 'lic'), true);
  assert.equal(matchesPolicySearch(life, 'lic-1001'), true);
  assert.equal(matchesPolicySearch(car, 'honda city'), true);
  assert.equal(matchesPolicySearch(basePolicies[1], 'vikram'), true);
  assert.equal(matchesPolicySearch(basePolicies[4], 'missing'), false);
});

test('matchesPolicyStatus partitions active policies cleanly and excludes inactive ones', () => {
  assert.equal(matchesPolicyStatus(basePolicies[0], 'overdue', getDays), true);
  assert.equal(matchesPolicyStatus(basePolicies[0], 'due_soon', getDays), false);
  assert.equal(matchesPolicyStatus(basePolicies[0], 'up_to_date', getDays), false);

  assert.equal(matchesPolicyStatus(basePolicies[1], 'due_soon', getDays), true);
  assert.equal(matchesPolicyStatus(basePolicies[2], 'due_soon', getDays), true);

  assert.equal(matchesPolicyStatus(basePolicies[3], 'up_to_date', getDays), true);
  assert.equal(matchesPolicyStatus(basePolicies[4], 'up_to_date', getDays), true);

  // Lapsed policy only appears under 'all'.
  assert.equal(matchesPolicyStatus(basePolicies[5], 'all', getDays), true);
  assert.equal(matchesPolicyStatus(basePolicies[5], 'overdue', getDays), false);
  assert.equal(matchesPolicyStatus(basePolicies[5], 'due_soon', getDays), false);
  assert.equal(matchesPolicyStatus(basePolicies[5], 'up_to_date', getDays), false);
});

test('filterPolicies combines category, status and search', () => {
  const result = filterPolicies(
    basePolicies,
    { category: 'health', status: 'due_soon', search: 'hdfc' },
    getDays,
  );
  assert.deepEqual(
    result.map((policy) => policy.id),
    [2],
  );
});

test('matchesPolicyCategory and filterPolicies include term_life and term under life, motor under vehicle, and unknown under other', () => {
  const termLifePolicy = { ...basePolicies[0], id: 99, category: 'term_life' };
  const termPolicy = { ...basePolicies[0], id: 100, category: 'term' };
  const motorPolicy = { ...basePolicies[2], id: 101, category: 'motor' };
  const homePolicy = { ...basePolicies[3], id: 102, category: 'home_content' };
  assert.equal(matchesPolicyCategory(termLifePolicy, 'all'), true);
  assert.equal(matchesPolicyCategory(termLifePolicy, 'life'), true);
  assert.equal(matchesPolicyCategory(termLifePolicy, 'health'), false);
  assert.equal(matchesPolicyCategory(termLifePolicy, 'other'), false);
  assert.equal(matchesPolicyCategory(termPolicy, 'life'), true);
  assert.equal(matchesPolicyCategory(termPolicy, 'other'), false);
  assert.equal(matchesPolicyCategory(motorPolicy, 'vehicle'), true);
  assert.equal(matchesPolicyCategory(motorPolicy, 'other'), false);
  assert.equal(matchesPolicyCategory(homePolicy, 'other'), true);
  assert.deepEqual(
    filterPolicies(
      [termLifePolicy, termPolicy, motorPolicy, homePolicy, basePolicies[1]],
      { category: 'life', status: 'all', search: '' },
      getDays,
    ).map((policy) => policy.id),
    [99, 100],
  );
  assert.deepEqual(
    filterPolicies(
      [termLifePolicy, termPolicy, motorPolicy, homePolicy, basePolicies[1]],
      { category: 'vehicle', status: 'all', search: '' },
      getDays,
    ).map((policy) => policy.id),
    [101],
  );
  assert.deepEqual(
    filterPolicies(
      [termLifePolicy, termPolicy, motorPolicy, homePolicy, basePolicies[1]],
      { category: 'other', status: 'all', search: '' },
      getDays,
    ).map((policy) => policy.id),
    [102],
  );
});

test('groupRenewalReminders groups active due policies into Overdue, Next 7 days and Next 30 days', () => {
  const groups = groupRenewalReminders(basePolicies, getDays);
  assert.deepEqual(
    groups.map((g) => ({
      label: g.label,
      ids: g.items.map((item) => item.policy.id),
    })),
    [
      { label: 'Overdue', ids: [1] },
      { label: 'Next 7 days', ids: [2] },
      { label: 'Next 30 days', ids: [3] },
    ],
  );
});

test('policyCategoryLabel formats term_life and unknown underscored values cleanly', () => {
  assert.equal(policyCategoryLabel('life'), 'Life');
  assert.equal(policyCategoryLabel('term_life'), 'Term life');
  assert.equal(policyCategoryLabel('health'), 'Health');
  assert.equal(policyCategoryLabel('vehicle'), 'Vehicle');
  assert.equal(policyCategoryLabel('other'), 'Other');
  assert.equal(policyCategoryLabel('critical_illness'), 'Critical illness');
  assert.equal(loanTypeLabel('home_loan'), 'Home loan');
  assert.equal(sourceLabel('bank_sync'), 'Bank sync');
  assert.equal(roleLabel('co_owner'), 'Co owner');
});
