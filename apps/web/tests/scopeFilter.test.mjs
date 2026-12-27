import test from 'node:test';
import assert from 'node:assert/strict';
import {
  describeScopeBanner,
  isScopeChipVisible,
  isScopeFilteredPath,
} from '../src/scopeFilter.ts';

test('isScopeFilteredPath identifies supported top-level ledger routes', () => {
  for (const path of [
    '/',
    '/assets',
    '/assets/',
    '/assets?category=gold',
    '/loans',
    '/insurance',
    '/businesses',
  ]) {
    assert.equal(isScopeFilteredPath(path), true, path);
  }
});

test('isScopeFilteredPath treats household-only and detail routes as unscoped', () => {
  for (const path of [
    '/history',
    '/history/',
    '/notifications',
    '/settings',
    '/settings#views',
    '/assets/12',
    '/loans/4',
    '/businesses/9',
    '/unknown',
  ]) {
    assert.equal(isScopeFilteredPath(path), false, path);
  }
});

test('describeScopeBanner returns null for default Household view', () => {
  assert.equal(describeScopeBanner('/', null, null), null);
  assert.equal(describeScopeBanner('/settings', null, null), null);
  assert.equal(describeScopeBanner('/history', null, null), null);
});

test('describeScopeBanner describes active member and custom view filters on scoped routes', () => {
  assert.deepEqual(describeScopeBanner('/', 'Priya', null), {
    mode: 'active',
    badge: 'Viewing: Priya’s share',
    message: 'Showing figures filtered to this scope.',
  });
  assert.deepEqual(describeScopeBanner('/assets', null, 'Parents'), {
    mode: 'active',
    badge: 'Viewing: Parents combined',
    message: 'Showing figures filtered to this scope.',
  });
});

test('scope chip visibility is limited to scoped routes', () => {
  for (const path of ['/', '/assets', '/assets?category=gold', '/loans', '/insurance', '/businesses']) {
    assert.equal(isScopeChipVisible(path), true, path);
  }
  for (const path of [
    '/history',
    '/notifications',
    '/settings',
    '/assets/12',
    '/loans/4',
    '/businesses/9',
  ]) {
    assert.equal(isScopeChipVisible(path), false, path);
  }
});

test('describeScopeBanner stays hidden on household-only routes with an active filter', () => {
  assert.equal(describeScopeBanner('/history', 'Priya', null), null);
  assert.equal(describeScopeBanner('/settings', null, 'Parents'), null);
  assert.equal(describeScopeBanner('/loans/4', 'Priya', null), null);
});
