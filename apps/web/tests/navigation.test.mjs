import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isBackendNavigationPath,
  safeNextPath,
  stripQueryParam,
} from '../src/navigation.ts';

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

test('backend navigation detection', () => {
  assert.equal(isBackendNavigationPath('/oauth/authorize?client_id=x'), true);
  assert.equal(isBackendNavigationPath('/api/v1/auth/login'), true);
  assert.equal(isBackendNavigationPath('/mcp/'), true);
  assert.equal(isBackendNavigationPath('/.well-known/oauth-protected-resource'), true);
  assert.equal(isBackendNavigationPath('/oauth/consent?client_id=x'), false);
  assert.equal(isBackendNavigationPath('/assets'), false);
  assert.equal(isBackendNavigationPath('https://evil.example/oauth/authorize'), false);
});
