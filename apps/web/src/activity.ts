import type { Activity } from './api';

export type ActivityGroup =
  | 'assets'
  | 'loans'
  | 'insurance'
  | 'snapshots'
  | 'household'
  | 'other';

export type ActivityGroupFilter = 'all' | ActivityGroup;

export interface ActivityFilter {
  query: string;
  group: ActivityGroupFilter;
  actor: string;
}

export interface ActivityDateGroup<T extends Activity = Activity> {
  dateKey: string;
  label: string;
  items: T[];
}

export const ACTIVITY_PAGE_SIZE = 15;

export const ACTIVITY_GROUP_OPTIONS: ReadonlyArray<{
  value: ActivityGroupFilter;
  label: string;
}> = [
  { value: 'all', label: 'All types' },
  { value: 'assets', label: 'Assets' },
  { value: 'loans', label: 'Loans' },
  { value: 'insurance', label: 'Insurance' },
  { value: 'snapshots', label: 'Snapshots' },
  { value: 'household', label: 'Household' },
];

export const ACTIVITY_OTHER_OPTION: { value: ActivityGroupFilter; label: string } = {
  value: 'other',
  label: 'Other',
};

const HOUSEHOLD_PREFIXES = [
  'household',
  'owner',
  'user',
  'invite',
  'view',
  'agent',
  'oauth',
  'auth',
  'income',
  'import',
];

/** Categorize a backend activity action into a History filter group. */
export function activityActionGroup(action: string): ActivityGroup {
  const normalized = action.trim().toLowerCase();
  if (!normalized) return 'other';
  if (normalized.startsWith('loan')) return 'loans';
  if (
    normalized.startsWith('insurance') ||
    normalized.startsWith('policy') ||
    normalized.startsWith('premium')
  ) {
    return 'insurance';
  }
  if (
    normalized.startsWith('asset') ||
    normalized.startsWith('business') ||
    normalized.startsWith('investment') ||
    normalized.startsWith('metal_rate')
  ) {
    return 'assets';
  }
  if (normalized.startsWith('snapshot')) return 'snapshots';
  if (HOUSEHOLD_PREFIXES.some((prefix) => normalized.startsWith(prefix))) {
    return 'household';
  }
  return 'other';
}

/** Sorted list of unique non-empty actor names across activity items. */
export function activityActors(items: readonly Activity[]): string[] {
  const unique = new Set<string>();
  for (const item of items) {
    const actor = item.actor?.trim();
    if (actor) unique.add(actor);
  }
  return [...unique].sort((a, b) => a.localeCompare(b));
}

/** Filter activity items by search query (summary, action, actor), category group, and actor. */
export function filterActivityItems<T extends Activity>(
  items: readonly T[],
  filter: ActivityFilter,
): T[] {
  const query = filter.query.trim().toLowerCase();
  const group = filter.group;
  const actor = filter.actor.trim();

  return items.filter((item) => {
    if (group !== 'all' && activityActionGroup(item.action) !== group) {
      return false;
    }
    if (actor && actor !== 'all' && (item.actor ?? '').trim() !== actor) {
      return false;
    }
    if (!query) return true;
    const haystack = `${item.summary} ${item.action} ${item.actor ?? ''}`.toLowerCase();
    return haystack.includes(query);
  });
}

function parseTimestamp(value: string): Date | null {
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(value);
  const normalized = hasZone ? value : `${value.replace(' ', 'T')}Z`;
  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

function kolkataDateKey(date: Date): string {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(date);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

/** Extract YYYY-MM-DD calendar date in Asia/Kolkata from an API timestamp or ISO date. */
export function activityDateKey(occurredAt: string | null | undefined): string {
  if (!occurredAt) return 'unknown';
  const dateOnly = /^(\d{4}-\d{2}-\d{2})$/.exec(occurredAt.trim());
  if (dateOnly) return dateOnly[1];
  const parsed = parseTimestamp(occurredAt);
  if (parsed) return kolkataDateKey(parsed);
  const prefix = /^(\d{4}-\d{2}-\d{2})/.exec(occurredAt.trim());
  return prefix ? prefix[1] : 'unknown';
}

function shiftIsoDate(isoDate: string, deltaDays: number): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!match) return null;
  const utc = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]) + deltaDays);
  const date = new Date(utc);
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, '0');
  const d = String(date.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function formatDateHeading(dateKey: string, todayIso: string): string {
  if (dateKey === 'unknown') return 'Earlier';
  if (dateKey === todayIso) return 'Today';
  const yesterdayIso = shiftIsoDate(todayIso, -1);
  if (yesterdayIso && dateKey === yesterdayIso) return 'Yesterday';
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateKey);
  if (!match) return dateKey;
  const utc = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: 'UTC',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(utc);
}

/** Group activity items chronologically by calendar date label (Today, Yesterday, or en-IN date). */
export function groupActivityByDate<T extends Activity>(
  items: readonly T[],
  todayIso: string,
): ActivityDateGroup<T>[] {
  const buckets = new Map<string, Array<{ item: T; time: number; index: number }>>();

  items.forEach((item, index) => {
    const key = activityDateKey(item.occurred_at);
    const parsed = parseTimestamp(item.occurred_at);
    const time = parsed ? parsed.getTime() : Number.NaN;
    const list = buckets.get(key);
    if (list) {
      list.push({ item, time, index });
    } else {
      buckets.set(key, [{ item, time, index }]);
    }
  });

  const sortedKeys = [...buckets.keys()].sort((a, b) => {
    if (a === 'unknown' && b === 'unknown') return 0;
    if (a === 'unknown') return 1;
    if (b === 'unknown') return -1;
    return b.localeCompare(a);
  });

  return sortedKeys.map((dateKey) => {
    const entries = buckets.get(dateKey) ?? [];
    entries.sort((a, b) => {
      if (Number.isFinite(a.time) && Number.isFinite(b.time) && a.time !== b.time) {
        return b.time - a.time;
      }
      return a.index - b.index;
    });
    return {
      dateKey,
      label: formatDateHeading(dateKey, todayIso),
      items: entries.map((entry) => entry.item),
    };
  });
}
