import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildCashflowTrend,
  buildLoanAmortizationSeries,
  computeEmergencyRunway,
  filterCashflowMonths,
  indianFinancialYearMonths,
  liquidAssetsBreakdown,
  liquidAssetsTotalPaise,
  recentMonthKeys,
  simulateLoanPrepayment,
} from '../src/analytics.ts';

test('recentMonthKeys returns chronological YYYY-MM window ending at given month', () => {
  const keys = recentMonthKeys('2026-03', 4);
  assert.deepEqual(keys, ['2025-12', '2026-01', '2026-02', '2026-03']);
  assert.equal(recentMonthKeys('2026-12', 12).length, 12);
  assert.deepEqual(recentMonthKeys('invalid', 12), []);
});

test('indianFinancialYearMonths returns Apr to Mar for the Indian FY', () => {
  const fy1 = indianFinancialYearMonths('2026-10');
  assert.equal(fy1.length, 12);
  assert.equal(fy1[0], '2026-04');
  assert.equal(fy1[11], '2027-03');

  const fy2 = indianFinancialYearMonths('2026-02');
  assert.equal(fy2.length, 12);
  assert.equal(fy2[0], '2025-04');
  assert.equal(fy2[11], '2026-03');
  assert.deepEqual(indianFinancialYearMonths('bad'), []);
});

test('filterCashflowMonths supports 6M, 12M, FY and All ranges', () => {
  const months = recentMonthKeys('2026-12', 18);
  assert.equal(filterCashflowMonths(months, '6M').length, 6);
  assert.equal(filterCashflowMonths(months, '6M')[0], '2026-07');
  assert.equal(filterCashflowMonths(months, '12M').length, 12);
  assert.equal(filterCashflowMonths(months, '12M')[0], '2026-01');
  assert.equal(filterCashflowMonths(months, 'All').length, 18);
  assert.deepEqual(filterCashflowMonths(months, 'FY', '2026-10'), [
    '2026-04',
    '2026-05',
    '2026-06',
    '2026-07',
    '2026-08',
    '2026-09',
    '2026-10',
    '2026-11',
    '2026-12',
  ]);
});

test('liquidAssetsTotalPaise sums only active liquid categories and cash overrides', () => {
  const assets = [
    { category: 'cash', status: 'active', current_value_paise: 100_000 },
    { category: 'bank', status: 'active', current_value_paise: 250_000 },
    { category: 'fd', status: 'active', current_value_paise: 500_000 },
    { category: 'rd', status: 'active', current_value_paise: 150_000 },
    { category: 'stocks', status: 'active', current_value_paise: 900_000 },
    { category: 'other', status: 'active', current_value_paise: 50_000, details: { asset_class: 'cash' } },
    { category: 'bank', status: 'archived', current_value_paise: 300_000 },
    { category: 'cash', status: 'active', current_value_paise: 200_000, current_value_available: false },
  ];
  assert.equal(liquidAssetsTotalPaise(assets), 1_050_000);

  const withoutFd = liquidAssetsBreakdown(assets, { excludeFixedDeposits: true });
  assert.equal(withoutFd.totalPaise, 400_000);
  assert.equal(withoutFd.fixedDepositTotalPaise, 650_000);
  assert.equal(withoutFd.items.length, 3);
});

test('buildCashflowTrend computes last 12 months, averages and handles empty months', () => {
  const months = recentMonthKeys('2026-12', 14);
  const income = { '2026-10': 10_000_000, '2026-11': 10_000_000, '2026-12': 12_000_000 };
  const expense = { '2026-10': 4_000_000, '2026-11': 6_000_000, '2026-12': 6_000_000 };

  const trend = buildCashflowTrend(months, income, expense);
  assert.equal(trend.points.length, 12);
  assert.equal(trend.points[0].month, '2026-01');
  assert.equal(trend.points[11].month, '2026-12');
  assert.equal(trend.points[11].label, 'Dec');
  assert.equal(trend.points[11].savingsPaise, 6_000_000);
  assert.equal(trend.points[11].savingsRatePct, 50);
  assert.equal(trend.points[0].savingsRatePct, null);
  assert.equal(trend.hasData, true);
  assert.equal(trend.totalSavingsPaise, 16_000_000);
  // Active expense months: 3 (Oct, Nov, Dec) -> 16,000,000 / 3 = 5,333,333
  assert.equal(trend.avgMonthlyExpensePaise, 5_333_333);
  // Total savings across income months: (6 + 4 + 6) / (10 + 10 + 12) = 16 / 32 = 50%
  assert.equal(trend.avgSavingsRatePct, 50);

  const sixMonth = buildCashflowTrend(months, income, expense, { range: '6M' });
  assert.equal(sixMonth.points.length, 6);
  assert.equal(sixMonth.points[0].month, '2026-07');

  const allMonths = buildCashflowTrend(months, income, expense, { range: 'All' });
  assert.equal(allMonths.points.length, 14);

  const empty = buildCashflowTrend(['2026-01', '2026-02'], {}, {});
  assert.equal(empty.hasData, false);
  assert.equal(empty.avgMonthlyExpensePaise, 0);
  assert.equal(empty.avgSavingsRatePct, null);
});

test('computeEmergencyRunway classifies strong, moderate, low and unknown with targetMonths', () => {
  assert.deepEqual(computeEmergencyRunway(600_000, 100_000), {
    months: 6,
    status: 'strong',
    targetMonths: 6,
    basis: 'total',
    gapPaise: 0,
    surplusPaise: 0,
  });
  assert.deepEqual(computeEmergencyRunway(350_000, 100_000), {
    months: 3.5,
    status: 'moderate',
    targetMonths: 6,
    basis: 'total',
    gapPaise: 250_000,
    surplusPaise: 0,
  });
  assert.deepEqual(computeEmergencyRunway(290_000, 100_000), {
    months: 2.9,
    status: 'low',
    targetMonths: 6,
    basis: 'total',
    gapPaise: 310_000,
    surplusPaise: 0,
  });
  assert.deepEqual(
    computeEmergencyRunway(900_000, 100_000, { targetMonths: 12, basis: 'essential' }),
    {
      months: 9,
      status: 'moderate',
      targetMonths: 12,
      basis: 'essential',
      gapPaise: 300_000,
      surplusPaise: 0,
    },
  );
  assert.deepEqual(
    computeEmergencyRunway(900_000, 100_000, { targetMonths: 3, basis: 'essential' }),
    {
      months: 9,
      status: 'strong',
      targetMonths: 3,
      basis: 'essential',
      gapPaise: 0,
      surplusPaise: 600_000,
    },
  );
  assert.equal(computeEmergencyRunway(500_000, 0).status, 'unknown');
});

test('simulateLoanPrepayment calculates savings for lump sum and extra EMI', () => {
  const baselineOnly = simulateLoanPrepayment({
    outstandingPaise: 100_000_000, // 10,00,000
    annualRatePct: 12,
    emiPaise: 2_224_445, // ~60 months at 12%
    lumpSumPaise: 0,
    extraMonthlyPaise: 0,
  });
  assert.equal(baselineOnly.nonAmortizing, false);
  assert.equal(baselineOnly.baselineMonths, 60);
  assert.equal(baselineOnly.newMonths, 60);
  assert.equal(baselineOnly.monthsSaved, 0);
  assert.equal(baselineOnly.interestSavedPaise, 0);

  const withExtras = simulateLoanPrepayment({
    outstandingPaise: 100_000_000,
    annualRatePct: 12,
    emiPaise: 2_224_445,
    lumpSumPaise: 15_000_000, // 1,50,000 lump sum
    extraMonthlyPaise: 500_000, // 5,000 extra per month
  });
  assert.equal(withExtras.nonAmortizing, false);
  assert.ok(withExtras.newMonths !== null && withExtras.baselineMonths !== null);
  assert.ok(withExtras.newMonths < withExtras.baselineMonths);
  assert.ok(withExtras.monthsSaved > 0);
  assert.ok(withExtras.interestSavedPaise > 0);
});

test('buildLoanAmortizationSeries emits monthly curves and exact payoff labels', () => {
  const series = buildLoanAmortizationSeries({
    outstandingPaise: 100_000_000,
    annualRatePct: 12,
    emiPaise: 2_224_445,
    lumpSumPaise: 15_000_000,
    extraMonthlyPaise: 500_000,
    startMonth: '2026-01',
  });
  assert.equal(series.nonAmortizing, false);
  assert.equal(series.baselineMonths, 60);
  assert.equal(series.points.length, 61);
  assert.equal(series.points[0].monthIndex, 0);
  assert.equal(series.points[0].month, '2026-01');
  assert.equal(series.points[0].baselineBalancePaise, 100_000_000);
  assert.equal(series.points[0].scenarioBalancePaise, 85_000_000);
  assert.equal(series.points[60].baselineBalancePaise, 0);
  assert.equal(series.points[60].scenarioBalancePaise, 0);
  assert.equal(series.baselinePayoffMonth, '2031-01');
  assert.equal(series.baselinePayoffLabel, 'Jan 2031');
  assert.ok(series.newMonths !== null && series.newMonths < 60);
  assert.ok(series.interestSavedPaise > 0);
  assert.ok(series.monthsSaved > 0);
  assert.equal(
    series.points[series.points.length - 1].cumulativeInterestSavedPaise,
    series.interestSavedPaise,
  );
});

test('simulateLoanPrepayment handles zero interest, full lump sum and non-amortizing loans', () => {
  const zeroRate = simulateLoanPrepayment({
    outstandingPaise: 1_200_000,
    annualRatePct: 0,
    emiPaise: 100_000,
    lumpSumPaise: 200_000,
    extraMonthlyPaise: 100_000,
  });
  assert.equal(zeroRate.nonAmortizing, false);
  assert.equal(zeroRate.baselineMonths, 12);
  assert.equal(zeroRate.baselineInterestPaise, 0);
  assert.equal(zeroRate.newMonths, 5);
  assert.equal(zeroRate.newInterestPaise, 0);
  assert.equal(zeroRate.monthsSaved, 7);
  assert.equal(zeroRate.interestSavedPaise, 0);

  const fullPayoff = simulateLoanPrepayment({
    outstandingPaise: 500_000,
    annualRatePct: 10,
    emiPaise: 50_000,
    lumpSumPaise: 600_000,
    extraMonthlyPaise: 0,
  });
  assert.equal(fullPayoff.nonAmortizing, false);
  assert.equal(fullPayoff.newMonths, 0);
  assert.equal(fullPayoff.newInterestPaise, 0);
  assert.equal(fullPayoff.monthsSaved, fullPayoff.baselineMonths);
  assert.equal(fullPayoff.interestSavedPaise, fullPayoff.baselineInterestPaise);

  const nonAmortizing = simulateLoanPrepayment({
    outstandingPaise: 10_000_000,
    annualRatePct: 18,
    emiPaise: 100_000, // less than monthly interest of 150,000
    lumpSumPaise: 0,
    extraMonthlyPaise: 0,
  });
  assert.equal(nonAmortizing.nonAmortizing, true);
  assert.equal(nonAmortizing.baselineMonths, null);
  assert.equal(nonAmortizing.newMonths, null);
  assert.equal(nonAmortizing.interestSavedPaise, 0);
  assert.equal(nonAmortizing.monthsSaved, 0);

  const nonAmortizingSeries = buildLoanAmortizationSeries({
    outstandingPaise: 10_000_000,
    annualRatePct: 18,
    emiPaise: 100_000,
    lumpSumPaise: 0,
    extraMonthlyPaise: 0,
  });
  assert.equal(nonAmortizingSeries.nonAmortizing, true);
  assert.equal(nonAmortizingSeries.points.length, 0);
});
