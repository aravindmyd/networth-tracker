import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_LOAN_SORT,
  loanDueUrgency,
  loanRepaidPercent,
  sortLoans,
  toggleLoanSort,
  weightedInterestRate,
} from '../src/loans.ts';

test('weightedInterestRate returns null for empty list', () => {
  assert.equal(weightedInterestRate([]), null);
});

test('weightedInterestRate returns null when all loans have zero or negative balance', () => {
  assert.equal(
    weightedInterestRate([
      { outstanding_principal_paise: 0, annual_rate_pct: 12 },
      { outstanding_principal_paise: -5000, annual_rate_pct: 10 },
    ]),
    null,
  );
});

test('weightedInterestRate returns exact rate for a single loan', () => {
  assert.equal(
    weightedInterestRate([{ outstanding_principal_paise: 100_000, annual_rate_pct: 10.5 }]),
    10.5,
  );
  assert.equal(
    weightedInterestRate([{ outstanding_principal_paise: 100_000, annual_rate_pct: '8.75' }]),
    8.75,
  );
});

test('weightedInterestRate computes balance-weighted average across multiple loans', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 300_000, annual_rate_pct: 8 },
    { outstanding_principal_paise: 100_000, annual_rate_pct: 12 },
  ]);
  // (300000 * 8 + 100000 * 12) / 400000 = 3600000 / 400000 = 9
  assert.equal(result, 9);
});

test('weightedInterestRate includes 0% interest loan with positive balance', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 100_000, annual_rate_pct: 12 },
    { outstanding_principal_paise: 100_000, annual_rate_pct: 0 },
  ]);
  assert.equal(result, 6);
});

test('weightedInterestRate excludes loans with missing, null, blank, NaN or negative rates', () => {
  const result = weightedInterestRate([
    { outstanding_principal_paise: 200_000, annual_rate_pct: 10 },
    { outstanding_principal_paise: 500_000, annual_rate_pct: null },
    { outstanding_principal_paise: 500_000, annual_rate_pct: undefined },
    { outstanding_principal_paise: 500_000, annual_rate_pct: '' },
    { outstanding_principal_paise: 500_000, annual_rate_pct: '   ' },
    { outstanding_principal_paise: 500_000, annual_rate_pct: Number.NaN },
    { outstanding_principal_paise: 500_000, annual_rate_pct: Number.POSITIVE_INFINITY },
    { outstanding_principal_paise: 500_000, annual_rate_pct: -2 },
    { outstanding_principal_paise: 0, annual_rate_pct: 18 },
  ]);
  assert.equal(result, 10);
});

test('weightedInterestRate returns null when no positive-balance loan has a valid rate', () => {
  assert.equal(
    weightedInterestRate([
      { outstanding_principal_paise: 100_000, annual_rate_pct: null },
      { outstanding_principal_paise: 200_000, annual_rate_pct: Number.NaN },
    ]),
    null,
  );
});

test('toggleLoanSort toggles active column and chooses sensible defaults', () => {
  assert.deepEqual(toggleLoanSort(DEFAULT_LOAN_SORT, 'name'), {
    key: 'name',
    direction: 'desc',
  });
  assert.deepEqual(toggleLoanSort(DEFAULT_LOAN_SORT, 'due'), {
    key: 'due',
    direction: 'asc',
  });
  assert.deepEqual(toggleLoanSort(DEFAULT_LOAN_SORT, 'outstanding'), {
    key: 'outstanding',
    direction: 'desc',
  });
  assert.deepEqual(toggleLoanSort({ key: 'due', direction: 'asc' }, 'due'), {
    key: 'due',
    direction: 'desc',
  });
  assert.deepEqual(toggleLoanSort(DEFAULT_LOAN_SORT, 'progress'), {
    key: 'progress',
    direction: 'desc',
  });
  assert.deepEqual(toggleLoanSort(DEFAULT_LOAN_SORT, 'last_payment'), {
    key: 'last_payment',
    direction: 'desc',
  });
});

test('loanRepaidPercent handles active, zero principal and closed loans', () => {
  assert.equal(
    loanRepaidPercent({ status: 'active', principal_paise: 1000, outstanding_principal_paise: 250 }),
    75,
  );
  assert.equal(
    loanRepaidPercent({ status: 'active', principal_paise: 0, outstanding_principal_paise: 0 }),
    0,
  );
  assert.equal(
    loanRepaidPercent({ status: 'closed', principal_paise: 0, outstanding_principal_paise: 0 }),
    100,
  );
});

test('loanDueUrgency classifies overdue, today, within 7 days and later', () => {
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: '2026-01-01' }, -2),
    { overdue: true, urgent: true, label: 'Overdue' },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: '2026-01-01' }, 0),
    { overdue: false, urgent: true, label: 'Today' },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: '2026-01-01' }, 3),
    { overdue: false, urgent: true, label: 'In 3d' },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: '2026-01-01' }, 7),
    { overdue: false, urgent: true, label: 'In 7d' },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: '2026-01-01' }, 8),
    { overdue: false, urgent: false, label: null },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'closed', next_due_on: '2026-01-01' }, -1),
    { overdue: false, urgent: false, label: null },
  );
  assert.deepEqual(
    loanDueUrgency({ status: 'active', next_due_on: null }, -1),
    { overdue: false, urgent: false, label: null },
  );
});

test('sortLoans places null due dates and null last payment dates last in both directions', () => {
  const loans = [
    {
      id: 1,
      name: 'Gamma',
      lender: 'SBI',
      type: 'personal',
      status: 'active',
      principal_paise: 100_000,
      outstanding_principal_paise: 20_000,
      emi_paise: 5_000,
      next_due_on: null,
      last_payment_on: null,
      closed_on: null,
    },
    {
      id: 2,
      name: 'Alpha',
      lender: 'HDFC',
      type: 'personal',
      status: 'active',
      principal_paise: 100_000,
      outstanding_principal_paise: 80_000,
      emi_paise: 10_000,
      next_due_on: '2026-05-10',
      last_payment_on: '2026-04-10',
      closed_on: null,
    },
    {
      id: 3,
      name: 'Beta',
      lender: 'Axis',
      type: 'gold',
      status: 'active',
      principal_paise: 100_000,
      outstanding_principal_paise: 50_000,
      emi_paise: 0,
      next_due_on: '2026-03-01',
      last_payment_on: '2026-04-20',
      closed_on: null,
    },
  ];

  assert.deepEqual(
    sortLoans(loans, { key: 'due', direction: 'asc' }).map((l) => l.name),
    ['Beta', 'Alpha', 'Gamma'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'due', direction: 'desc' }).map((l) => l.name),
    ['Alpha', 'Beta', 'Gamma'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'last_payment', direction: 'desc' }).map((l) => l.name),
    ['Beta', 'Alpha', 'Gamma'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'last_payment', direction: 'asc' }).map((l) => l.name),
    ['Alpha', 'Beta', 'Gamma'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'outstanding', direction: 'desc' }).map((l) => l.name),
    ['Alpha', 'Beta', 'Gamma'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'progress', direction: 'desc' }).map((l) => l.name),
    ['Gamma', 'Beta', 'Alpha'],
  );
  assert.deepEqual(
    sortLoans(loans, { key: 'lender', direction: 'asc' }).map((l) => l.name),
    ['Beta', 'Alpha', 'Gamma'],
  );
});
