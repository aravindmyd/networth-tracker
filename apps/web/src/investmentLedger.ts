// Pure helpers for the derived per-member investment sub-ledger panel.

export type MemberOwnershipState =
  | 'unassigned'
  | 'allocated'
  | 'partial'
  | 'over_allocated';

export interface MemberLedgerLike {
  owner: string;
}

export interface MemberReconciliationLike {
  share_total_pct: string;
  unallocated_share_pct: string;
  reconciles: boolean;
}

function percentValue(text: string): number {
  const parsed = Number(text.replace('%', '').trim());
  return Number.isFinite(parsed) ? parsed : 0;
}

/** Keep the selected member if still present (after an ownership edit), else fall back first. */
export function resolveMemberLedger<T extends MemberLedgerLike>(
  members: T[],
  selectedOwner: string | null,
): T | null {
  if (members.length === 0) return null;
  return members.find((member) => member.owner === selectedOwner) ?? members[0];
}

/** Clear a selected owner once removed so a later re-add does not resurrect the selection. */
export function pruneSelectedMember(
  members: MemberLedgerLike[],
  selectedOwner: string | null,
): string | null {
  if (selectedOwner === null) return null;
  return members.some((member) => member.owner === selectedOwner) ? selectedOwner : null;
}

/** Roving tab stop / arrow-key target for the member tablist (null for unrelated keys). */
export function nextMemberTabIndex(
  key: string,
  currentIndex: number,
  count: number,
): number | null {
  if (count <= 0) return null;
  const current = ((currentIndex % count) + count) % count;
  if (key === 'ArrowRight' || key === 'ArrowDown') return (current + 1) % count;
  if (key === 'ArrowLeft' || key === 'ArrowUp') return (current - 1 + count) % count;
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  return null;
}

/** Honest ownership/legacy notice for the member sub-ledger section (null when normal). */
export function ownershipNotice(
  state: MemberOwnershipState,
  reconciliation: MemberReconciliationLike,
): string | null {
  if (state === 'partial') {
    const total =
      percentValue(reconciliation.share_total_pct) >= 100
        ? 'less than 100%'
        : reconciliation.share_total_pct;
    const unallocated =
      percentValue(reconciliation.unallocated_share_pct) > 0
        ? reconciliation.unallocated_share_pct
        : 'a non-zero remainder';
    return `Ownership shares total ${total}; ${unallocated} is unallocated. Member sub-ledgers cover only the allocated shares; the household ledger is unchanged.`;
  }
  if (state === 'over_allocated') {
    const total =
      percentValue(reconciliation.share_total_pct) > 100
        ? reconciliation.share_total_pct
        : 'more than 100%';
    return `Ownership shares total ${total} (above 100%). Member flows are normalised proportionally so they never exceed the household ledger.`;
  }
  if (state === 'allocated' && !reconciliation.reconciles) {
    return 'Member totals do not reconcile to the household ledger for this legacy ownership split.';
  }
  return null;
}

/** Caption explaining XIRR solution/coverage for a member or household figure. */
export function xirrCoverageCaption(covered: boolean, flowCount: number): string {
  const flows = `${flowCount} dated ${flowCount === 1 ? 'flow' : 'flows'}`;
  if (covered) return `annualised, money-weighted · ${flows}`;
  if (flowCount === 0) return 'no dated cash flows';
  return `unavailable — no solution from ${flows}`;
}
