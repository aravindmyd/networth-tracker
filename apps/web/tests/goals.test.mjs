import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  goalLinkLabel,
  goalPaceView,
  goalProgressBarValue,
  goalProgressPctLabel,
  goalRemainingView,
  goalStatusClass,
  goalStatusLabel,
  goalTimeLeftView,
  summarizeGoalsByMember,
  validateGoalDraft,
} from '../src/goals.ts';

test('goalStatusLabel and goalStatusClass map known and unknown statuses', () => {
  assert.equal(goalStatusLabel('active'), 'Active');
  assert.equal(goalStatusLabel('achieved'), 'Achieved');
  assert.equal(goalStatusLabel('paused'), 'Paused');
  assert.equal(goalStatusLabel('archived'), 'Archived');
  assert.equal(goalStatusLabel('mystery'), 'mystery');

  assert.equal(goalStatusClass('active'), 'status-active');
  assert.equal(goalStatusClass('achieved'), 'status-achieved');
  assert.equal(goalStatusClass('paused'), 'status-paused');
  assert.equal(goalStatusClass('archived'), 'status-muted');
  assert.equal(goalStatusClass('mystery'), 'status-muted');
});

test('goalProgressPctLabel formats one decimal and guards non-finite values', () => {
  assert.equal(goalProgressPctLabel({ progress_pct: 45 }), '45.0% funded');
  assert.equal(goalProgressPctLabel({ progress_pct: 0 }), '0.0% funded');
  assert.equal(goalProgressPctLabel({ progress_pct: 112.4 }), '112.4% funded');
  assert.equal(goalProgressPctLabel({ progress_pct: Number.NaN }), '0.0% funded');
  assert.equal(goalProgressPctLabel({ progress_pct: Number.POSITIVE_INFINITY }), '0.0% funded');
});

test('goalProgressBarValue clamps the visual fill to 0..100', () => {
  assert.equal(goalProgressBarValue({ progress_pct: 45 }), 45);
  assert.equal(goalProgressBarValue({ progress_pct: 112.4 }), 100);
  assert.equal(goalProgressBarValue({ progress_pct: -5 }), 0);
  assert.equal(goalProgressBarValue({ progress_pct: Number.NaN }), 0);
});

test('goalRemainingView shows exact remaining amount or fully funded', () => {
  assert.deepEqual(goalRemainingView({ remaining_paise: 55_000_000 }), {
    text: '₹5,50,000',
    tone: 'default',
  });
  assert.deepEqual(goalRemainingView({ remaining_paise: 0 }), {
    text: 'Fully funded',
    tone: 'positive',
  });
  assert.deepEqual(goalRemainingView({ remaining_paise: -100 }), {
    text: 'Fully funded',
    tone: 'positive',
  });
});

test('goalPaceView handles monthly pace, completed goals and missing targets', () => {
  assert.deepEqual(
    goalPaceView({ remaining_paise: 55_000_000, required_monthly_paise: 2_291_700 }),
    { text: '₹22,917', tone: 'default' },
  );
  assert.deepEqual(
    goalPaceView({ remaining_paise: 0, required_monthly_paise: 0 }),
    { text: 'None', tone: 'muted' },
  );
  assert.deepEqual(
    goalPaceView({ remaining_paise: 100, required_monthly_paise: null }),
    { text: 'Not set', tone: 'muted' },
  );
});

test('goalTimeLeftView handles missing dates, past due and month counts', () => {
  assert.deepEqual(
    goalTimeLeftView({ target_date: null, past_due: false, months_left: null }),
    { text: 'No deadline', tone: 'muted' },
  );
  assert.deepEqual(
    goalTimeLeftView({ target_date: '2026-01-01', past_due: true, months_left: 0 }),
    { text: '0 months left', tone: 'negative' },
  );
  assert.deepEqual(
    goalTimeLeftView({ target_date: '2027-01-01', past_due: false, months_left: 1 }),
    { text: '1 month left', tone: 'default' },
  );
  assert.deepEqual(
    goalTimeLeftView({ target_date: '2028-12-01', past_due: false, months_left: 24 }),
    { text: '24 months left', tone: 'default' },
  );
  assert.deepEqual(
    goalTimeLeftView({ target_date: '2028-12-01', past_due: false, months_left: null }),
    { text: 'Not set', tone: 'muted' },
  );
});

test('goalLinkLabel resolves assets and categories and marks missing assets', () => {
  const assets = new Map([[1, { id: 1, name: 'HDFC Bank' }]]);
  assert.equal(
    goalLinkLabel({ link_type: 'asset', asset_id: 1, category: null }, assets),
    'HDFC Bank',
  );
  assert.equal(
    goalLinkLabel({ link_type: 'asset', asset_id: 99, category: null }, assets),
    'Inactive or unavailable asset',
  );
  assert.equal(
    goalLinkLabel({ link_type: 'asset', asset_id: null, category: null }, assets),
    'Inactive or unavailable asset',
  );
  assert.equal(
    goalLinkLabel({ link_type: 'category', asset_id: null, category: 'mutual_funds' }, assets),
    'Mutual funds',
  );
});

const validDraft = () => ({
  name: 'Emergency fund',
  target: '500000',
  target_date: '2027-12-31',
  owner: 'Priya',
  status: 'active',
  notes: 'Six months of expenses',
  links: [
    { link_type: 'asset', target: '12', allocation_pct: '100' },
    { link_type: 'category', target: 'mutual_funds', allocation_pct: '25' },
  ],
});

test('validateGoalDraft reports missing name and target in order', () => {
  const result = validateGoalDraft({
    name: '',
    target: '',
    target_date: '',
    owner: '',
    status: 'active',
    notes: '',
    links: [],
  });
  assert.deepEqual(result.errors, {
    name: 'Enter a goal name.',
    target: 'Enter a target amount greater than zero.',
  });
  assert.deepEqual(result.order, ['name', 'target']);
});

test('validateGoalDraft leaves only the blank name error when the target is valid', () => {
  const result = validateGoalDraft({ ...validDraft(), name: '   ', links: [] });
  assert.deepEqual(result.errors, { name: 'Enter a goal name.' });
  assert.deepEqual(result.order, ['name', 'target']);
});

test('validateGoalDraft rejects invalid target amounts', () => {
  for (const target of ['0', '-5', '', 'abc', '12.345']) {
    const result = validateGoalDraft({ ...validDraft(), target, links: [] });
    assert.equal(
      result.errors.target,
      'Enter a target amount greater than zero.',
      `target ${JSON.stringify(target)}`,
    );
  }
});

test('validateGoalDraft validates link targets and whole-number allocations', () => {
  const missingTarget = validateGoalDraft({
    ...validDraft(),
    links: [{ link_type: 'asset', target: '', allocation_pct: '100' }],
  });
  assert.equal(missingTarget.errors['link-0-target'], 'Choose an asset or category.');
  assert.equal(missingTarget.errors['link-0-pct'], undefined);

  for (const pct of ['', '0', '101', '12.5']) {
    const result = validateGoalDraft({
      ...validDraft(),
      links: [{ link_type: 'asset', target: '12', allocation_pct: pct }],
    });
    assert.equal(
      result.errors['link-0-pct'],
      'Enter a whole number from 1 to 100.',
      `allocation ${JSON.stringify(pct)}`,
    );
  }

  for (const pct of ['1', '100']) {
    const result = validateGoalDraft({
      ...validDraft(),
      links: [{ link_type: 'asset', target: '12', allocation_pct: pct }],
    });
    assert.deepEqual(result.errors, {});
  }
});

test('validateGoalDraft flags duplicate links on the later row only', () => {
  const duplicateAsset = validateGoalDraft({
    ...validDraft(),
    links: [
      { link_type: 'asset', target: '12', allocation_pct: '50' },
      { link_type: 'asset', target: '12', allocation_pct: '50' },
    ],
  });
  assert.deepEqual(duplicateAsset.errors, {
    'link-1-target': 'Already linked in another row.',
  });

  const duplicateCategory = validateGoalDraft({
    ...validDraft(),
    links: [
      { link_type: 'category', target: 'mutual_funds', allocation_pct: '50' },
      { link_type: 'category', target: 'mutual_funds', allocation_pct: '25' },
    ],
  });
  assert.deepEqual(duplicateCategory.errors, {
    'link-1-target': 'Already linked in another row.',
  });

  const distinct = validateGoalDraft({
    ...validDraft(),
    links: [
      { link_type: 'asset', target: '12', allocation_pct: '50' },
      { link_type: 'category', target: '12', allocation_pct: '50' },
      { link_type: 'asset', target: '13', allocation_pct: '100' },
    ],
  });
  assert.deepEqual(distinct.errors, {});
});

test('validateGoalDraft returns full field order for a valid draft', () => {
  const result = validateGoalDraft(validDraft());
  assert.deepEqual(result.errors, {});
  assert.deepEqual(result.order, [
    'name',
    'target',
    'link-0-target',
    'link-0-pct',
    'link-1-target',
    'link-1-pct',
  ]);
});

test('Goals page uses goal-specific primitives instead of missing utilities', () => {
  const source = readFileSync(new URL('../src/pages/Goals.tsx', import.meta.url), 'utf8');
  for (const forbidden of [
    'row-between',
    'gap-sm',
    'gap-xs',
    'form-section',
    'panel-list',
    'dash-stats',
    'className="row',
    'className="danger',
  ]) {
    assert.equal(source.includes(forbidden), false, `Goals.tsx still uses ${forbidden}`);
  }
  for (const required of [
    'formatShortDate',
    'Money',
    'categoryLabel',
    'FormErrorSummary',
    'validateGoalDraft',
    'summary-cards-4',
    'goal-list',
    'goal-filters',
  ]) {
    assert.ok(source.includes(required), `Goals.tsx should use ${required}`);
  }
});

test('summarizeGoalsByMember groups owners, keeps Shared last, and clamps bar progress', () => {
  const result = summarizeGoalsByMember([
    { owner: 'Priya', target_amount_paise: 100_000, current_paise: 120_000 },
    { owner: null, target_amount_paise: 500_000, current_paise: 250_000 },
    { owner: 'Aravind', target_amount_paise: 400_000, current_paise: 100_000 },
    { owner: 'Aravind', target_amount_paise: 100_000, current_paise: 150_000 },
    { owner: '   ', target_amount_paise: 500_000, current_paise: 250_000 },
  ]);
  assert.deepEqual(
    result.map((item) => ({
      label: item.label,
      owner: item.owner,
      goalCount: item.goalCount,
      targetPaise: item.targetPaise,
      currentPaise: item.currentPaise,
      progressPct: item.progressPct,
      barValue: item.barValue,
    })),
    [
      {
        label: 'Aravind',
        owner: 'Aravind',
        goalCount: 2,
        targetPaise: 500_000,
        currentPaise: 250_000,
        progressPct: 50,
        barValue: 50,
      },
      {
        label: 'Priya',
        owner: 'Priya',
        goalCount: 1,
        targetPaise: 100_000,
        currentPaise: 120_000,
        progressPct: 120,
        barValue: 100,
      },
      {
        label: 'Shared',
        owner: null,
        goalCount: 2,
        targetPaise: 1_000_000,
        currentPaise: 500_000,
        progressPct: 50,
        barValue: 50,
      },
    ],
  );
  assert.deepEqual(summarizeGoalsByMember([]), []);
});
