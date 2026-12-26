import test from 'node:test';
import assert from 'node:assert/strict';
import {
  nextMemberTabIndex,
  ownershipNotice,
  pruneSelectedMember,
  resolveMemberLedger,
  xirrCoverageCaption,
} from '../src/investmentLedger.ts';

test('resolveMemberLedger keeps a selected member and falls back to the first', () => {
  const members = [{ owner: 'Asha' }, { owner: 'Ben' }];
  assert.equal(resolveMemberLedger(members, 'Ben')?.owner, 'Ben');
  assert.equal(resolveMemberLedger(members, 'Asha')?.owner, 'Asha');
  assert.equal(resolveMemberLedger(members, 'Removed')?.owner, 'Asha');
  assert.equal(resolveMemberLedger(members, null)?.owner, 'Asha');
  assert.equal(resolveMemberLedger([], 'Ben'), null);
});

test('pruneSelectedMember clears a removed selection so it cannot resurrect later', () => {
  const members = [{ owner: 'Asha' }, { owner: 'Ben' }];
  assert.equal(pruneSelectedMember(members, 'Ben'), 'Ben');
  assert.equal(pruneSelectedMember(members, 'Removed'), null);
  assert.equal(pruneSelectedMember(members, null), null);
  assert.equal(pruneSelectedMember([], 'Ben'), null);
});

test('nextMemberTabIndex wraps arrows and handles Home/End/unknown keys', () => {
  assert.equal(nextMemberTabIndex('ArrowRight', 0, 3), 1);
  assert.equal(nextMemberTabIndex('ArrowRight', 2, 3), 0);
  assert.equal(nextMemberTabIndex('ArrowDown', 1, 3), 2);
  assert.equal(nextMemberTabIndex('ArrowLeft', 0, 3), 2);
  assert.equal(nextMemberTabIndex('ArrowUp', 2, 3), 1);
  assert.equal(nextMemberTabIndex('Home', 2, 3), 0);
  assert.equal(nextMemberTabIndex('End', 0, 3), 2);
  assert.equal(nextMemberTabIndex('Enter', 1, 3), null);
  assert.equal(nextMemberTabIndex('ArrowRight', 0, 0), null);
  assert.equal(nextMemberTabIndex('ArrowRight', 1, 1), 0);
});

test('ownershipNotice explains legacy partial, over-allocated and mismatch states', () => {
  assert.equal(
    ownershipNotice('allocated', {
      share_total_pct: '100.0%',
      unallocated_share_pct: '0.0%',
      reconciles: true,
    }),
    null,
  );
  assert.equal(
    ownershipNotice('unassigned', {
      share_total_pct: '0.0%',
      unallocated_share_pct: '100.0%',
      reconciles: false,
    }),
    null,
  );
  assert.match(
    ownershipNotice('partial', {
      share_total_pct: '50.0%',
      unallocated_share_pct: '50.0%',
      reconciles: false,
    }) ?? '',
    /50\.0% is unallocated/,
  );
  assert.match(
    ownershipNotice('over_allocated', {
      share_total_pct: '120.0%',
      unallocated_share_pct: '0.0%',
      reconciles: true,
    }) ?? '',
    /above 100%/,
  );
  assert.match(
    ownershipNotice('allocated', {
      share_total_pct: '100.0%',
      unallocated_share_pct: '0.0%',
      reconciles: false,
    }) ?? '',
    /do not reconcile/,
  );
});

test('ownershipNotice preserves fractional partial/over remainders without hiding them', () => {
  const partial = ownershipNotice('partial', {
    share_total_pct: '99.99%',
    unallocated_share_pct: '0.01%',
    reconciles: false,
  });
  assert.match(partial ?? '', /99\.99%/);
  assert.match(partial ?? '', /0\.01% is unallocated/);

  const over = ownershipNotice('over_allocated', {
    share_total_pct: '100.04%',
    unallocated_share_pct: '0.0%',
    reconciles: true,
  });
  assert.match(over ?? '', /100\.04%/);
  assert.match(over ?? '', /above 100%/);

  // Defensive fallback if an older API payload rounded the boundary values.
  assert.match(
    ownershipNotice('partial', {
      share_total_pct: '100.0%',
      unallocated_share_pct: '0.0%',
      reconciles: false,
    }) ?? '',
    /less than 100%.*non-zero remainder is unallocated/,
  );
  assert.match(
    ownershipNotice('over_allocated', {
      share_total_pct: '100.0%',
      unallocated_share_pct: '0.0%',
      reconciles: true,
    }) ?? '',
    /more than 100% \(above 100%\)/,
  );
});

test('xirrCoverageCaption exposes solution and dated-flow coverage honestly', () => {
  assert.equal(xirrCoverageCaption(true, 4), 'annualised, money-weighted · 4 dated flows');
  assert.equal(xirrCoverageCaption(true, 1), 'annualised, money-weighted · 1 dated flow');
  assert.equal(xirrCoverageCaption(false, 1), 'unavailable — no solution from 1 dated flow');
  assert.equal(xirrCoverageCaption(false, 3), 'unavailable — no solution from 3 dated flows');
  assert.equal(xirrCoverageCaption(false, 0), 'no dated cash flows');
});
