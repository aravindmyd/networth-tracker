import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isBackendNavigationPath,
  isNavHrefActive,
  NAV_GROUPS,
  QUICK_ADD_ITEMS,
  safeNextPath,
  stripQueryParam,
} from '../src/navigation.ts';

const at = (pathname, search = '', hash = '') => ({ pathname, search, hash });

test('safeNextPath accepts same-origin app and OAuth paths', () => {
  assert.equal(safeNextPath('/oauth/consent?client_id=x'), '/oauth/consent?client_id=x');
  assert.equal(safeNextPath('/assets?category=gold'), '/assets?category=gold');
  assert.equal(safeNextPath('/oauth/authorize?client_id=x'), '/oauth/authorize?client_id=x');
});

test('safeNextPath rejects open redirects and auth recursion', () => {
  for (const value of [
    null,
    '',
    'https://evil.example',
    '//evil.example',
    '/\\evil.example',
    '/oauth\\evil.example',
    '/login',
    '/register?next=/x',
    '/forgot-password',
    '/forgot-password?next=/assets',
    '/reset-password?token=abc',
    '/reset-password/abc',
    '/oauth/authorize\\n',
    '/%0d%0aSet-Cookie:x',
  ]) {
    assert.equal(safeNextPath(value), null, String(value));
  }
});

test('stripQueryParam removes reset tokens from the URL', () => {
  assert.equal(
    stripQueryParam(
      'https://wealth.example/reset-password?token=secret-token&next=%2Fassets#top',
      'token',
    ),
    '/reset-password?next=%2Fassets#top',
  );
  assert.equal(
    stripQueryParam('https://wealth.example/reset-password?token=secret-token', 'token'),
    '/reset-password',
  );
  assert.equal(
    stripQueryParam('https://wealth.example/reset-password?next=%2Fassets', 'token'),
    'https://wealth.example/reset-password?next=%2Fassets',
  );
});

test('sidebar navigation groups Home, Wealth, Spending, Records and Household links', () => {
  assert.deepEqual(
    NAV_GROUPS.map((group) => [group.id, group.label]),
    [
      ['home', 'Home'],
      ['wealth', 'Wealth'],
      ['spending', 'Spending'],
      ['records', 'Records'],
      ['household', 'Household'],
    ],
  );
  const labels = (id) =>
    NAV_GROUPS.find((group) => group.id === id).items.map((item) => item.label);
  assert.deepEqual(labels('home'), ['Dashboard', 'Analytics']);
  assert.deepEqual(labels('wealth'), ['Assets', 'Loans', 'Insurance', 'Businesses', 'Goals']);
  assert.deepEqual(labels('spending'), ['Expenses', 'Credit cards']);
  assert.deepEqual(labels('records'), ['History', 'Activity', 'Notifications']);
  assert.deepEqual(labels('household'), ['Members', 'Views', 'Settings']);
  assert.ok(QUICK_ADD_ITEMS.some((item) => item.to === '/goals?new=1'));
  for (const group of NAV_GROUPS) {
    assert.ok(group.items.length > 0, `${group.id} must not be empty`);
    for (const item of group.items) {
      assert.ok(item.to.startsWith('/'), `${item.label} target must be an app path`);
      assert.ok(item.icon, `${item.label} needs an icon`);
    }
  }
  const household = NAV_GROUPS.find((group) => group.id === 'household');
  assert.equal(household.items[0].to, '/settings#members');
  assert.equal(household.items[1].to, '/settings#views');
});

test('quick add entries target the create flows including snapshot ?new=1', () => {
  assert.deepEqual(
    QUICK_ADD_ITEMS.map((item) => [item.to, item.label]),
    [
      ['/expenses?new=1', 'Add expense'],
      ['/assets?new=1', 'Add asset'],
      ['/loans?new=1', 'Add loan'],
      ['/insurance?new=1', 'Add policy'],
      ['/history?new=1', 'Add snapshot'],
      ['/businesses?new=1', 'Add business'],
      ['/goals?new=1', 'Add goal'],
    ],
  );
});

test('isNavHrefActive distinguishes history, activity and settings sections', () => {
  assert.equal(isNavHrefActive('/', at('/')), true);
  assert.equal(isNavHrefActive('/', at('/assets')), false);
  assert.equal(isNavHrefActive('/assets', at('/assets')), true);
  assert.equal(isNavHrefActive('/assets', at('/assets/12')), true);
  assert.equal(isNavHrefActive('/loans', at('/loans/4')), true);
  assert.equal(isNavHrefActive('/assets', at('/businesses')), false);

  assert.equal(isNavHrefActive('/history', at('/history')), true);
  assert.equal(isNavHrefActive('/history', at('/history', '?tab=activity')), false);
  assert.equal(isNavHrefActive('/history?tab=activity', at('/history')), false);
  assert.equal(
    isNavHrefActive('/history?tab=activity', at('/history', '?tab=activity')),
    true,
  );
  assert.equal(isNavHrefActive('/history?tab=activity', at('/history', '', '#activity')), true);

  assert.equal(isNavHrefActive('/settings', at('/settings')), true);
  assert.equal(isNavHrefActive('/settings', at('/settings', '', '#income')), true);
  assert.equal(isNavHrefActive('/settings', at('/settings', '', '#members')), false);
  assert.equal(isNavHrefActive('/settings#members', at('/settings', '', '#members')), true);
  assert.equal(isNavHrefActive('/settings#members', at('/settings', '', '#views')), false);
  assert.equal(isNavHrefActive('/settings#views', at('/settings', '', '#views')), true);
  assert.equal(isNavHrefActive('/notifications', at('/notifications')), true);
  assert.equal(isNavHrefActive('/credit-cards', at('/credit-cards')), true);
  assert.equal(isNavHrefActive('/credit-cards', at('/assets')), false);
});

test('backend navigation detection', () => {
  assert.equal(isBackendNavigationPath('/oauth/authorize?client_id=x'), true);
  assert.equal(isBackendNavigationPath('/api/v1/auth/login'), true);
  assert.equal(isBackendNavigationPath('/mcp/'), true);
  assert.equal(isBackendNavigationPath('/.well-known/oauth-protected-resource'), true);
  assert.equal(isBackendNavigationPath('/oauth/consent?client_id=x'), false);
  assert.equal(isBackendNavigationPath('/assets'), false);
  assert.equal(isBackendNavigationPath('https://evil.example/oauth/authorize'), false);
});
