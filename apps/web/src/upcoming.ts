// Pure grouping, labeling, severity and count helpers for upcoming due items.

import { relativeDueLabel } from './format.ts';

export const UPCOMING_DAYS = 30;

export const UPCOMING_GROUPS = ['Overdue', 'Next 7 days', 'Next 30 days'] as const;
export type UpcomingGroupLabel = (typeof UPCOMING_GROUPS)[number];

export type UpcomingKind =
  | 'emi'
  | 'insurance_premium'
  | 'loan_maturity'
  | 'gold_loan_maturity'
  | 'credit_card_bill';

export type UpcomingSeverity = 'overdue' | 'soon' | 'normal';

export interface UpcomingItemLike {
  kind: UpcomingKind;
  source_type?: string;
  source_id: number;
  title: string;
  due_date: string;
  days_until: number;
  overdue: boolean;
  amount_paise: number | null;
  loan_id: number | null;
  policy_id: number | null;
  asset_id?: number | null;
  credit_card_id?: number | null;
}

export interface UpcomingGroup<T extends UpcomingItemLike> {
  label: UpcomingGroupLabel;
  items: T[];
}

export interface UpcomingAttentionCounts {
  total: number;
  overdue: number;
  next7: number;
  next30: number;
}

export const UPCOMING_KIND_LABELS: Record<UpcomingKind, string> = {
  emi: 'EMI',
  insurance_premium: 'Insurance premium',
  loan_maturity: 'Loan maturity',
  gold_loan_maturity: 'Gold loan closing',
  credit_card_bill: 'Credit card bill',
};

export function upcomingGroup(
  item: Pick<UpcomingItemLike, 'overdue' | 'days_until'>,
): UpcomingGroupLabel | null {
  if (item.overdue || item.days_until < 0) return 'Overdue';
  if (item.days_until <= 7) return 'Next 7 days';
  if (item.days_until <= UPCOMING_DAYS) return 'Next 30 days';
  return null;
}

export function upcomingSeverity(
  item: Pick<UpcomingItemLike, 'overdue' | 'days_until'>,
): UpcomingSeverity {
  if (item.overdue || item.days_until < 0) return 'overdue';
  if (item.days_until <= 7) return 'soon';
  return 'normal';
}

export function upcomingDueLabel(item: Pick<UpcomingItemLike, 'days_until'>): string {
  return relativeDueLabel(item.days_until);
}

export function upcomingHref(
  item: Pick<UpcomingItemLike, 'loan_id' | 'policy_id' | 'asset_id' | 'credit_card_id'> & {
    kind?: UpcomingKind;
  },
): string | null {
  if (item.loan_id !== null) return `/loans/${item.loan_id}`;
  if (item.policy_id !== null) return '/insurance';
  if (item.asset_id !== undefined && item.asset_id !== null) return `/assets/${item.asset_id}`;
  if (
    item.kind === 'credit_card_bill' ||
    (item.credit_card_id !== undefined && item.credit_card_id !== null)
  ) {
    return '/credit-cards';
  }
  return null;
}

export function groupUpcomingItems<T extends UpcomingItemLike>(
  items: readonly T[],
): UpcomingGroup<T>[] {
  return UPCOMING_GROUPS.map((label) => ({
    label,
    items: items.filter((item) => upcomingGroup(item) === label),
  })).filter((group) => group.items.length > 0);
}

/** Stable identity for one scheduled due item (same source, kind and due date). */
export function upcomingItemId(
  item: Pick<UpcomingItemLike, 'kind' | 'source_id' | 'due_date'>,
): string {
  return `${item.kind}:${item.source_id}:${item.due_date}`;
}

export interface NotificationKeyInput {
  kind: string;
  source_type?: string | null;
  source_id?: number | null;
  due_date?: string | null;
  period?: string | null;
}

/**
 * Canonical dismissal key shared across badge counts, bell popover and Notifications page.
 * Matches backend ``notification_item_key`` format: ``kind:entity_type:entity_id:due_date``.
 */
export function notificationItemKey(item: NotificationKeyInput): string {
  const entityType = (item.source_type ?? '').trim() || defaultSourceType(item.kind);
  const entityId = item.source_id ?? 0;
  const datePart =
    item.due_date && item.due_date.trim()
      ? item.due_date.trim().slice(0, 10)
      : item.period && item.period.trim()
        ? item.period.trim()
        : 'none';
  return `${item.kind}:${entityType}:${entityId}:${datePart}`;
}

function defaultSourceType(kind: string): string {
  if (kind === 'insurance_premium') return 'insurance_policy';
  if (kind === 'credit_card_bill') return 'credit_card_bill';
  if (kind === 'valuation' || kind === 'stale_valuation') return 'asset';
  return 'loan';
}

/** Filter out upcoming items whose canonical notification key has been dismissed. */
export function filterDismissedUpcoming<T extends NotificationKeyInput>(
  items: readonly T[],
  dismissedKeys: ReadonlySet<string>,
): T[] {
  if (dismissedKeys.size === 0) return [...items];
  return items.filter((item) => !dismissedKeys.has(notificationItemKey(item)));
}

/** Drop duplicate upcoming rows while preserving the first occurrence order. */
export function uniqueUpcomingItems<T extends UpcomingItemLike>(items: readonly T[]): T[] {
  const seen = new Set<string>();
  const unique: T[] = [];
  for (const item of items) {
    const id = upcomingItemId(item);
    if (seen.has(id)) continue;
    seen.add(id);
    unique.push(item);
  }
  return unique;
}

const UPCOMING_GROUP_RANK: Record<UpcomingGroupLabel, number> = {
  Overdue: 0,
  'Next 7 days': 1,
  'Next 30 days': 2,
};

/**
 * Top attention items across the coming window: deduplicated, overdue first then
 * due soonest, limited to `limit` (default five).
 */
export function selectUpcomingAttention<T extends UpcomingItemLike>(
  items: readonly T[],
  limit = 5,
): T[] {
  const max = Math.max(0, limit);
  if (max === 0) return [];
  return uniqueUpcomingItems(items)
    .filter((item) => upcomingGroup(item) !== null)
    .sort((a, b) => {
      const groupA = upcomingGroup(a) as UpcomingGroupLabel;
      const groupB = upcomingGroup(b) as UpcomingGroupLabel;
      const byGroup = UPCOMING_GROUP_RANK[groupA] - UPCOMING_GROUP_RANK[groupB];
      if (byGroup !== 0) return byGroup;
      if (a.days_until !== b.days_until) return a.days_until - b.days_until;
      return a.due_date.localeCompare(b.due_date);
    })
    .slice(0, max);
}

export function countUpcomingAttention(
  items: readonly Pick<UpcomingItemLike, 'overdue' | 'days_until'>[],
): UpcomingAttentionCounts {
  let overdue = 0;
  let next7 = 0;
  let next30 = 0;

  for (const item of items) {
    const group = upcomingGroup(item);
    if (group === 'Overdue') overdue += 1;
    else if (group === 'Next 7 days') next7 += 1;
    else if (group === 'Next 30 days') next30 += 1;
  }

  return {
    total: overdue + next7 + next30,
    overdue,
    next7,
    next30,
  };
}

export function upcomingBadgeAriaLabel(
  counts: Pick<UpcomingAttentionCounts, 'total' | 'overdue'>,
): string {
  if (counts.total === 0) return 'Notifications';
  if (counts.overdue > 0) {
    return `Notifications (${counts.total} due, ${counts.overdue} overdue)`;
  }
  return `Notifications (${counts.total} due)`;
}
