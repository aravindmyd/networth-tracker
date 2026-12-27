export const SEARCH_RESULT_LIMIT = 16;
export const RECENT_SEARCH_LIMIT = 5;
export const RECENT_SEARCH_STORAGE_KEY = 'wt.searchRecent';

export type RecentSearchKind = 'page' | 'asset' | 'business' | 'loan' | 'policy';

export interface RecentSearchItem {
  key: string;
  label: string;
  sub: string;
  href: string;
  kind: RecentSearchKind;
}

export interface SearchableItem {
  title: string;
}

export interface SearchResultGroups<T extends SearchableItem> {
  pages: T[];
  assets: T[];
  businesses: T[];
  loans: T[];
  policies: T[];
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function searchShortcutLabel(platform?: string): '⌘K' | 'Ctrl K' {
  const target =
    platform !== undefined
      ? platform
      : typeof navigator !== 'undefined'
        ? (navigator.platform || navigator.userAgent || '')
        : '';
  return /Mac|iPhone|iPad|iPod/i.test(target) ? '⌘K' : 'Ctrl K';
}

function matchRank(title: string, query: string): number {
  const normalized = title.trim().toLowerCase();
  if (normalized === query) return 0;
  if (normalized.startsWith(query)) return 1;
  if (normalized.includes(query)) return 2;
  return 3;
}

function rankGroup<T extends SearchableItem>(items: T[], query: string): Array<{ item: T; rank: number }> {
  return items
    .map((item, index) => ({ item, rank: matchRank(item.title, query), index }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(({ item, rank }) => ({ item, rank }));
}

export function prioritizeSearchResults<T extends SearchableItem>(
  groups: SearchResultGroups<T>,
  query: string,
  limit = SEARCH_RESULT_LIMIT,
): T[] {
  const q = query.trim().toLowerCase();
  if (!q) {
    return [
      ...groups.pages,
      ...groups.assets,
      ...groups.businesses,
      ...groups.loans,
      ...groups.policies,
    ].slice(0, limit);
  }

  const entityGroups: Array<{ order: number; entries: Array<{ item: T; rank: number }> }> = [
    { order: 0, entries: rankGroup(groups.assets, q) },
    { order: 1, entries: rankGroup(groups.businesses, q) },
    { order: 2, entries: rankGroup(groups.loans, q) },
    { order: 3, entries: rankGroup(groups.policies, q) },
  ]
    .filter((group) => group.entries.length > 0)
    .sort((a, b) => a.entries[0].rank - b.entries[0].rank || a.order - b.order);

  const orderedEntities = entityGroups.flatMap((group) => group.entries.map((entry) => entry.item));
  const orderedPages = rankGroup(groups.pages, q).map((entry) => entry.item);

  return [...orderedEntities, ...orderedPages].slice(0, limit);
}

const VALID_KINDS = new Set<RecentSearchKind>(['page', 'asset', 'business', 'loan', 'policy']);

function defaultStorage(): StorageLike | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

function isRecentSearchItem(value: unknown): value is RecentSearchItem {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.key === 'string' &&
    typeof candidate.label === 'string' &&
    typeof candidate.sub === 'string' &&
    typeof candidate.href === 'string' &&
    typeof candidate.kind === 'string' &&
    VALID_KINDS.has(candidate.kind as RecentSearchKind)
  );
}

export function readRecentSearches(storage: StorageLike | null = defaultStorage()): RecentSearchItem[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(RECENT_SEARCH_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isRecentSearchItem).slice(0, RECENT_SEARCH_LIMIT);
  } catch {
    return [];
  }
}

export function recordRecentSearch(
  item: RecentSearchItem,
  storage: StorageLike | null = defaultStorage(),
): RecentSearchItem[] {
  const existing = readRecentSearches(storage);
  const next = [item, ...existing.filter((entry) => entry.key !== item.key)].slice(
    0,
    RECENT_SEARCH_LIMIT,
  );
  if (storage) {
    try {
      storage.setItem(RECENT_SEARCH_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage write errors (quota exceeded, private browsing, etc.).
    }
  }
  return next;
}
