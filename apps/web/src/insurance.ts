// Pure filtering, grouping and summary helpers for the Insurance page.

import { relativeDueLabel } from './format.ts';

export type PolicyStatusFilter = 'all' | 'overdue' | 'due_soon' | 'up_to_date';

export interface PolicyDueStatus {
  text: string;
  tone: 'normal' | 'soon' | 'overdue';
}

export function policyDueStatus(days: number | null): PolicyDueStatus {
  if (days === null) return { text: '', tone: 'normal' };
  const text = relativeDueLabel(days);
  if (days <= 0) return { text, tone: 'overdue' };
  if (days <= 30) return { text, tone: 'soon' };
  return { text, tone: 'normal' };
}

export const POLICY_STATUS_FILTERS: ReadonlyArray<{ value: PolicyStatusFilter; label: string }> = [
  { value: 'all', label: 'All statuses' },
  { value: 'overdue', label: 'Overdue' },
  { value: 'due_soon', label: 'Due soon (30d)' },
  { value: 'up_to_date', label: 'Active / Up to date' },
];

export const RENEWAL_GROUPS = ['Overdue', 'Next 7 days', 'Next 30 days'] as const;
export type RenewalGroupLabel = (typeof RENEWAL_GROUPS)[number];

export interface PolicyLike {
  id: number;
  name: string;
  category: string;
  status: string;
  owner: string | null;
  insurer: string | null;
  policy_no: string | null;
  covered: string | null;
  premium_paise: number;
  frequency: string;
  next_due_on: string | null;
}

export interface RenewalItem<T extends PolicyLike> {
  policy: T;
  days: number;
}

export interface RenewalGroup<T extends PolicyLike> {
  label: RenewalGroupLabel;
  items: RenewalItem<T>[];
}

const FREQUENCY_MULTIPLIER: Record<string, number> = {
  monthly: 12,
  quarterly: 4,
  half_yearly: 2,
  annual: 1,
  yearly: 1,
  semi_annual: 2,
  biennial: 1 / 2,
  triennial: 1 / 3,
};

export function annualPremium(policy: Pick<PolicyLike, 'premium_paise' | 'frequency'>): number {
  return Math.round(policy.premium_paise * (FREQUENCY_MULTIPLIER[policy.frequency] ?? 1));
}

export function policyDueDays(
  policy: Pick<PolicyLike, 'next_due_on'>,
  getDays: (dateISO: string) => number | null,
): number | null {
  if (!policy.next_due_on) return null;
  return getDays(policy.next_due_on);
}

export function renewalGroupForDays(days: number | null): RenewalGroupLabel | null {
  if (days === null || days > 30) return null;
  if (days < 0) return 'Overdue';
  if (days <= 7) return 'Next 7 days';
  return 'Next 30 days';
}

export function matchesPolicySearch(policy: PolicyLike, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const fields = [policy.name, policy.insurer, policy.policy_no, policy.covered, policy.owner];
  return fields.some((field) => (field ?? '').toLowerCase().includes(q));
}

export function matchesPolicyStatus(
  policy: PolicyLike,
  statusFilter: PolicyStatusFilter,
  getDays: (dateISO: string) => number | null,
): boolean {
  if (statusFilter === 'all') return true;
  if (policy.status !== 'active') return false;
  const days = policyDueDays(policy, getDays);
  if (statusFilter === 'overdue') return days !== null && days < 0;
  if (statusFilter === 'due_soon') return days !== null && days >= 0 && days <= 30;
  return days === null || days > 30;
}

export function matchesPolicyCategory(policy: PolicyLike, category: string): boolean {
  if (category === 'all') return true;
  if (category === 'life') {
    return (
      policy.category === 'life' ||
      policy.category === 'term_life' ||
      policy.category === 'term'
    );
  }
  if (category === 'vehicle') {
    return policy.category === 'vehicle' || policy.category === 'motor';
  }
  if (category === 'other') {
    return (
      policy.category === 'other' ||
      (!matchesPolicyCategory(policy, 'life') &&
        !matchesPolicyCategory(policy, 'health') &&
        !matchesPolicyCategory(policy, 'vehicle'))
    );
  }
  return policy.category === category;
}

export function filterPolicies<T extends PolicyLike>(
  policies: readonly T[],
  filters: {
    category: string;
    status: PolicyStatusFilter;
    search: string;
  },
  getDays: (dateISO: string) => number | null,
): T[] {
  return policies.filter((policy) => {
    if (!matchesPolicyCategory(policy, filters.category)) return false;
    if (!matchesPolicyStatus(policy, filters.status, getDays)) return false;
    return matchesPolicySearch(policy, filters.search);
  });
}

export function groupRenewalReminders<T extends PolicyLike>(
  policies: readonly T[],
  getDays: (dateISO: string) => number | null,
): RenewalGroup<T>[] {
  const buckets: Record<RenewalGroupLabel, RenewalItem<T>[]> = {
    Overdue: [],
    'Next 7 days': [],
    'Next 30 days': [],
  };

  for (const policy of policies) {
    if (policy.status !== 'active') continue;
    const days = policyDueDays(policy, getDays);
    const group = renewalGroupForDays(days);
    if (group === null || days === null) continue;
    buckets[group].push({ policy, days });
  }

  return RENEWAL_GROUPS.map((label) => ({
    label,
    items: buckets[label].sort((a, b) => a.days - b.days || a.policy.name.localeCompare(b.policy.name)),
  })).filter((group) => group.items.length > 0);
}
