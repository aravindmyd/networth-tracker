import test from 'node:test';
import assert from 'node:assert/strict';
import {
  RECENT_SEARCH_LIMIT,
  prioritizeSearchResults,
  readRecentSearches,
  recordRecentSearch,
  searchShortcutLabel,
} from '../src/searchPalette.ts';

function createMemoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
  };
}

test('searchShortcutLabel returns platform-appropriate shortcut', () => {
  assert.equal(searchShortcutLabel('MacIntel'), '⌘K');
  assert.equal(searchShortcutLabel('macOS'), '⌘K');
  assert.equal(searchShortcutLabel('iPhone'), '⌘K');
  assert.equal(searchShortcutLabel('iPad'), '⌘K');
  assert.equal(searchShortcutLabel('iPod'), '⌘K');
  assert.equal(searchShortcutLabel('Win32'), 'Ctrl K');
  assert.equal(searchShortcutLabel('Linux x86_64'), 'Ctrl K');
  assert.equal(searchShortcutLabel('Android'), 'Ctrl K');
  assert.equal(searchShortcutLabel(''), 'Ctrl K');
});

test('prioritizeSearchResults puts matching data entities ahead of pages', () => {
  const result = prioritizeSearchResults(
    {
      pages: [
        { key: 'p1', group: 'Pages', title: 'Assets' },
        { key: 'p2', group: 'Pages', title: 'Dashboard' },
      ],
      assets: [{ key: 'a1', group: 'Assets', title: 'HDFC Equity Fund' }],
      businesses: [{ key: 'b1', group: 'Businesses', title: 'Asset Advisors LLP' }],
      loans: [{ key: 'l1', group: 'Loans', title: 'Asset Loan' }],
      policies: [{ key: 'i1', group: 'Insurance', title: 'Asset Shield' }],
    },
    'asset',
  );

  assert.deepEqual(
    result.map((item) => item.key),
    ['b1', 'l1', 'i1', 'a1', 'p1', 'p2'],
  );
});

test('prioritizeSearchResults ranks exact and prefix matches first within and across entity groups', () => {
  const result = prioritizeSearchResults(
    {
      pages: [{ key: 'p-home', group: 'Pages', title: 'Home Loans' }],
      assets: [
        { key: 'a-sub', group: 'Assets', title: 'My Home Reserve' },
        { key: 'a-prefix', group: 'Assets', title: 'Home Equity' },
      ],
      businesses: [{ key: 'b-exact', group: 'Businesses', title: 'Home' }],
      loans: [{ key: 'l-sub', group: 'Loans', title: 'Second Home Loan' }],
      policies: [],
    },
    'home',
  );

  assert.deepEqual(
    result.map((item) => item.key),
    ['b-exact', 'a-prefix', 'a-sub', 'l-sub', 'p-home'],
  );
});

test('prioritizeSearchResults keeps empty query order and applies cap limit', () => {
  const pages = Array.from({ length: 4 }, (_, i) => ({ key: `p${i}`, title: `Page ${i}` }));
  const assets = Array.from({ length: 20 }, (_, i) => ({ key: `a${i}`, title: `Asset ${i}` }));

  const emptyResult = prioritizeSearchResults(
    { pages, assets, businesses: [], loans: [], policies: [] },
    '   ',
    6,
  );
  assert.deepEqual(
    emptyResult.map((item) => item.key),
    ['p0', 'p1', 'p2', 'p3', 'a0', 'a1'],
  );

  const cappedQuery = prioritizeSearchResults(
    { pages, assets, businesses: [], loans: [], policies: [] },
    'asset',
    5,
  );
  assert.equal(cappedQuery.length, 5);
  assert.ok(cappedQuery.every((item) => item.key.startsWith('a')));
});

test('recordRecentSearch deduplicates, caps length, and handles broken storage', () => {
  const storage = createMemoryStorage();
  for (let i = 1; i <= RECENT_SEARCH_LIMIT + 2; i += 1) {
    recordRecentSearch(
      { key: `asset-${i}`, label: `Asset ${i}`, sub: 'Equity', href: `/assets/${i}`, kind: 'asset' },
      storage,
    );
  }
  let saved = readRecentSearches(storage);
  assert.equal(saved.length, RECENT_SEARCH_LIMIT);
  assert.equal(saved[0].key, `asset-${RECENT_SEARCH_LIMIT + 2}`);

  recordRecentSearch(
    { key: 'asset-4', label: 'Asset 4', sub: 'Equity', href: '/assets/4', kind: 'asset' },
    storage,
  );
  saved = readRecentSearches(storage);
  assert.equal(saved.length, RECENT_SEARCH_LIMIT);
  assert.equal(saved[0].key, 'asset-4');
  assert.equal(saved.filter((item) => item.key === 'asset-4').length, 1);

  const broken = {
    getItem() {
      throw new Error('blocked');
    },
    setItem() {
      throw new Error('blocked');
    },
  };
  assert.deepEqual(readRecentSearches(broken), []);
  assert.equal(
    recordRecentSearch(
      { key: 'page-assets', label: 'Assets', sub: 'All assets', href: '/assets', kind: 'page' },
      broken,
    ).length,
    1,
  );
});
