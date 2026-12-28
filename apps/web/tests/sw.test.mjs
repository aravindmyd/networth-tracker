import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const SW_SOURCE = readFileSync(new URL('../public/sw.js', import.meta.url), 'utf8');
const ORIGIN = 'http://wealth.test';

function requestKey(request) {
  if (typeof request === 'string') return new URL(request, `${ORIGIN}/`).href;
  return new URL(request.url, `${ORIGIN}/`).href;
}

class FakeCache {
  constructor() {
    this.entries = new Map();
  }

  async match(request) {
    const value = this.entries.get(requestKey(request));
    return value ? value.clone() : undefined;
  }

  async put(request, response) {
    this.entries.set(requestKey(request), response.clone());
  }

  async delete(request) {
    return this.entries.delete(requestKey(request));
  }

  async keys() {
    return [...this.entries.keys()].map((url) => ({ url }));
  }
}

class FakeCacheStorage {
  constructor() {
    this.caches = new Map();
  }

  async open(name) {
    if (!this.caches.has(name)) this.caches.set(name, new FakeCache());
    return this.caches.get(name);
  }

  async keys() {
    return [...this.caches.keys()];
  }

  async delete(name) {
    return this.caches.delete(name);
  }

  async match(request) {
    for (const cache of this.caches.values()) {
      const found = await cache.match(request);
      if (found) return found;
    }
    return undefined;
  }
}

function html(body, headers = {}) {
  return new Response(body, {
    status: 200,
    headers: { 'content-type': 'text/html; charset=utf-8', ...headers },
  });
}

function shellHtml(marker = 'v1', extraHead = '') {
  return `<!doctype html><html><head>${extraHead}<script type="module" src="/assets/index-abc.js"></script></head><body><div id="root">${marker}</div></body></html>`;
}

function js(body, headers = {}) {
  return new Response(body, {
    status: 200,
    headers: { 'content-type': 'text/javascript; charset=utf-8', ...headers },
  });
}

function css(body, headers = {}) {
  return new Response(body, {
    status: 200,
    headers: { 'content-type': 'text/css; charset=utf-8', ...headers },
  });
}

function json(body, headers = {}) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'content-type': 'application/manifest+json', ...headers },
  });
}

function request(url, { method = 'GET', headers = {}, mode = 'cors' } = {}) {
  return { url: new URL(url, `${ORIGIN}/`).href, method, headers: new Headers(headers), mode };
}

function loadServiceWorker(
  fetchImpl,
  { scope = `${ORIGIN}/`, scriptUrl = `${ORIGIN}/sw.js`, active = null } = {},
) {
  const listeners = new Map();
  const skipped = [];
  const claimed = [];
  const postedMessages = [];
  const matchAllOptions = [];
  const cacheStorage = new FakeCacheStorage();
  const windowClients = [
    {
      postMessage: (message) => {
        postedMessages.push(message);
      },
    },
  ];
  const self = {
    location: new URL(scriptUrl),
    registration: { scope, active },
    clients: {
      claim: async () => {
        claimed.push(true);
      },
      matchAll: async (options) => {
        matchAllOptions.push(options);
        return windowClients;
      },
    },
    skipWaiting: async () => {
      skipped.push(true);
    },
    addEventListener: (type, handler) => listeners.set(type, handler),
  };
  const context = {
    self,
    caches: cacheStorage,
    fetch: fetchImpl,
    Response,
    Request,
    Headers,
    URL,
    console,
    setTimeout,
    clearTimeout,
  };
  vm.createContext(context);
  vm.runInContext(SW_SOURCE, context, { filename: 'sw.js' });

  async function dispatchFetch(req) {
    let responded = null;
    listeners.get('fetch')({
      request: req,
      respondWith: (promise) => {
        responded = promise;
      },
    });
    if (!responded) return null;
    return await responded;
  }

  async function dispatchLifecycle(type) {
    let waited = null;
    listeners.get(type)({
      waitUntil: (promise) => {
        waited = promise;
      },
    });
    if (waited) await waited;
  }

  async function dispatchMessage(data, extra = {}) {
    let waited = null;
    listeners.get('message')({
      data,
      ...extra,
      waitUntil: (promise) => {
        waited = promise;
      },
    });
    if (waited) await waited;
  }

  return {
    policy: self.__wtSwPolicy,
    listeners,
    cacheStorage,
    skipped,
    claimed,
    postedMessages,
    matchAllOptions,
    dispatchFetch,
    dispatchLifecycle,
    dispatchMessage,
  };
}

function defaultRoutes(overrides = {}) {
  const routes = {
    '/': () => html(shellHtml('v1')),
    '/offline.html': () => html('<h1>Offline page</h1>'),
    '/manifest.webmanifest': () => json({ name: 'Wealth Tracker', short_name: 'Wealth' }),
    '/assets/index-abc.js': () => js('console.log("app")'),
    '/assets/index-abc.css': () => css('body{}'),
    ...overrides,
  };
  return routes;
}

function routeFetcher(routes, state = {}) {
  const calls = [];
  const fn = async (input) => {
    calls.push(new URL(input.url ?? input).pathname);
    if (state.online === false || fn.online === false) throw new TypeError('Failed to fetch');
    const pathname = new URL(input.url ?? input).pathname;
    if (routes[pathname]) return routes[pathname]();
    if (pathname.startsWith('/icons/') || pathname.startsWith('/app/icons/')) {
      return new Response('png', { status: 200, headers: { 'content-type': 'image/png' } });
    }
    return new Response('', { status: 404 });
  };
  fn.calls = calls;
  return fn;
}

test('canonicalAppPath handles root and subpath scopes, decoding and traversal safely', () => {
  const { policy } = loadServiceWorker(async () => new Response(null, { status: 404 }));
  assert.equal(policy.currentBaseUrl(), `${ORIGIN}/`);
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/api/v1`), '/api/v1');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/assets/app.js`), '/assets/app.js');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/`), '/');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/%61pi/v1`), '/api/v1');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/assets/../api/v1`), '/api/v1');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/assets/%2e%2e/api/v1`), '/api/v1');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/assets/foo%2ejs`), '/assets/foo.js');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/api%2Fv1`), null);
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/%252fapi`), null);
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/%2e%2e/secret`), '/secret');
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/%252e%252e/secret`), null);
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/%E0%A4%A`), null);
  assert.equal(policy.canonicalAppPath(`${ORIGIN}/a%5Cb`), null);
  assert.equal(policy.canonicalAppPath('https://other.test/assets/app.js'), null);

  const subpath = loadServiceWorker(async () => new Response(null, { status: 404 }), {
    scope: `${ORIGIN}/app/`,
    scriptUrl: `${ORIGIN}/app/sw.js`,
  }).policy;
  assert.equal(subpath.currentBaseUrl(), `${ORIGIN}/app/`);
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app`), '/');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/`), '/');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/assets/app.js`), '/assets/app.js');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/api/v1`), '/api/v1');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/%61pi/v1`), '/api/v1');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/assets/%2e%2e/api/v1`), '/api/v1');
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/api/v1`), null);
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/apple/api`), null);
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/%2e%2e/secret`), null);
  assert.equal(subpath.canonicalAppPath(`${ORIGIN}/app/api%2Fv1`), null);
});

test('service worker excludes API, MCP, auth, health and docs on root and subpath scopes', () => {
  const { policy } = loadServiceWorker(async () => new Response(null, { status: 404 }));
  for (const path of [
    '/api',
    '/api/v1/networth',
    '/mcp',
    '/mcp/',
    '/health',
    '/ready',
    '/ready/',
    '/oauth',
    '/oauth/token',
    '/oauth/authorize',
    '/.well-known/oauth-protected-resource',
    '/openapi.json',
    '/docs',
    '/docs/oauth2-redirect',
    '/redoc',
  ]) {
    assert.equal(policy.isExcludedPath(path), true, path);
  }
  for (const path of [
    '/',
    '/assets',
    '/login',
    '/manifest.webmanifest',
    '/assets/app.js',
    '/icons/icon-192.png',
  ]) {
    assert.equal(policy.isExcludedPath(path), false, path);
  }
  for (const req of [
    request('/api'),
    request('/api/v1/networth'),
    request('/mcp/'),
    request('/oauth/token'),
    request('/.well-known/oauth-protected-resource'),
    request('/health'),
    request('/ready'),
    request('/docs'),
    request('/openapi.json'),
    request('/sw.js'),
    request('/%61pi/v1/networth'),
    request('/api%2Fv1/networth'),
    request('/assets/%2e%2e/api/v1'),
    request('/assets/../api/v1'),
    request('/%E0%A4%A'),
  ]) {
    assert.equal(policy.shouldHandleRequest(req), false, req.url);
  }
  assert.equal(policy.shouldHandleRequest(request('/assets/app.js')), true);
  assert.equal(policy.shouldHandleRequest(request('/assets', { mode: 'navigate' })), true);
  assert.equal(policy.shouldHandleRequest(request('/index.html')), true);
  assert.equal(policy.shouldHandleRequest(request(`${ORIGIN}/assets/app.js`, { method: 'POST' })), false);
  assert.equal(
    policy.shouldHandleRequest(request(`${ORIGIN}/assets/app.js`, { headers: { Range: 'bytes=0-4' } })),
    false,
  );
  assert.equal(
    policy.shouldHandleRequest(
      request(`${ORIGIN}/assets/app.js`, { headers: { Authorization: 'Bearer secret' } }),
    ),
    false,
  );
  assert.equal(policy.shouldHandleRequest(request('https://cdn.example/assets/app.js')), false);

  const subpath = loadServiceWorker(async () => new Response(null, { status: 404 }), {
    scope: `${ORIGIN}/app/`,
    scriptUrl: `${ORIGIN}/app/sw.js`,
  }).policy;
  for (const url of [
    `${ORIGIN}/app/api/v1/networth`,
    `${ORIGIN}/app/api`,
    `${ORIGIN}/app/%61pi/v1`,
    `${ORIGIN}/app/api%2Fv1`,
    `${ORIGIN}/app/assets/%2e%2e/api/v1`,
    `${ORIGIN}/app/mcp/`,
    `${ORIGIN}/app/oauth/token`,
    `${ORIGIN}/app/.well-known/oauth-protected-resource`,
    `${ORIGIN}/app/health`,
    `${ORIGIN}/app/ready`,
    `${ORIGIN}/app/docs`,
    `${ORIGIN}/app/openapi.json`,
    `${ORIGIN}/app/sw.js`,
    `${ORIGIN}/api/v1/networth`,
  ]) {
    assert.equal(subpath.shouldHandleRequest(request(url)), false, url);
  }
  assert.equal(subpath.shouldHandleRequest(request(`${ORIGIN}/app/assets/app.js`)), true);
  assert.equal(subpath.shouldHandleRequest(request(`${ORIGIN}/app/`, { mode: 'navigate' })), true);
});

test('service worker cacheability respects no-store, private, Set-Cookie, Vary lists and type', () => {
  const { policy } = loadServiceWorker(async () => new Response(null, { status: 404 }));
  assert.equal(policy.isCacheableResponse(js('ok')), true);
  assert.equal(policy.isCacheableResponse(js('ok', { 'cache-control': 'no-cache' })), true);
  assert.equal(policy.isCacheableResponse(js('ok', { 'cache-control': 'no-store' })), false);
  assert.equal(policy.isCacheableResponse(js('ok', { 'cache-control': 'private, max-age=60' })), false);
  // Set-Cookie is hidden from browser SW Response.headers; defense-in-depth test only.
  assert.equal(policy.isCacheableResponse(js('ok', { 'set-cookie': 'wt_session=secret' })), false);
  assert.equal(policy.isCacheableResponse(js('ok', { vary: 'Accept-Encoding' })), true);
  assert.equal(policy.isCacheableResponse(js('ok', { vary: 'Accept-Encoding, *' })), false);
  assert.equal(policy.isCacheableResponse(js('ok', { vary: 'Accept-Encoding, Cookie' })), false);
  assert.equal(
    policy.isCacheableResponse(js('ok', { vary: 'Accept-Encoding, Authorization' })),
    false,
  );
  assert.equal(policy.isCacheableResponse(new Response('missing', { status: 404 })), false);
  assert.equal(
    policy.isCacheableResponse({ ok: true, status: 200, type: 'opaque', headers: new Headers() }),
    false,
  );
  assert.equal(
    policy.isCacheableResponse({ ok: true, status: 200, type: 'cors', headers: new Headers() }),
    false,
  );
  assert.equal(policy.isHtmlResponse(html('<div id="root"></div>')), true);
  assert.equal(policy.isHtmlResponse(js('console.log(1)')), false);
  assert.equal(policy.looksLikeAppShellHtml(shellHtml()), true);
  assert.equal(policy.looksLikeAppShellHtml('<h1>Maintenance</h1>'), false);
});

test('service worker static allowlist rejects arbitrary same-origin GETs', () => {
  const { policy } = loadServiceWorker(async () => new Response(null, { status: 404 }));
  for (const path of [
    '/assets/app.js',
    '/assets/index-abc.css',
    '/icons/icon-192.png',
    '/manifest.webmanifest',
    '/offline.html',
  ]) {
    assert.equal(policy.isCacheableStaticPath(path), true, path);
  }
  for (const path of [
    '/assets/',
    '/icons/',
    '/assets/index.html',
    '/icons/foo.html',
    '/',
    '/index.html',
    '/login',
    '/reset-password',
    '/robots.txt',
    '/downloads/report.csv',
    '/assetsx/app.js',
    '/api/v1/networth',
    '/sw.js',
  ]) {
    assert.equal(policy.isCacheableStaticPath(path), false, path);
  }
});

test('service worker extracts only same-origin static shell assets and skips HTML/other links', () => {
  const { policy } = loadServiceWorker(async () => new Response(null, { status: 404 }));
  const index = `<!doctype html><html><head>
    <link rel="manifest" href="/manifest.webmanifest">
    <link rel="stylesheet" href="/assets/index-abc.css">
    <link rel="modulepreload" href="/assets/chunk.js">
    <link rel="icon" href="/icons/icon.svg">
    <link rel="alternate" href="/assets/alternate.js">
    <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">
    <link rel="stylesheet" href="/assets/print.html">
    <link rel="icon" href="data:image/svg+xml,%3Csvg%3E">
    <script type="module" crossorigin src="/assets/index-xyz.js"></script>
  </head><body><div id="root"></div></body></html>`;

  assert.deepEqual([...policy.extractShellAssetUrls(index, `${ORIGIN}/`)], [
    `${ORIGIN}/manifest.webmanifest`,
    `${ORIGIN}/assets/index-abc.css`,
    `${ORIGIN}/assets/chunk.js`,
    `${ORIGIN}/icons/icon.svg`,
    `${ORIGIN}/assets/index-xyz.js`,
  ]);

  assert.deepEqual(
    [
      ...policy.extractShellAssetUrls(
        '<link rel="stylesheet" href="assets/app.css"><script src="/assets/other.js"></script><script src="/app/assets/ok.js"></script>',
        `${ORIGIN}/app/`,
      ),
    ],
    [`${ORIGIN}/app/assets/app.css`, `${ORIGIN}/app/assets/ok.js`],
  );
});

test('service worker only intercepts navigations and allowlisted static paths', async () => {
  let fetches = 0;
  const { dispatchFetch } = loadServiceWorker(async () => {
    fetches += 1;
    return new Response('ok');
  });
  for (const req of [
    request('/api/v1/networth'),
    request('/api/v1/auth/login', { method: 'POST' }),
    request('/mcp/'),
    request('/health'),
    request('/oauth/token'),
    request('/robots.txt'),
    request('/downloads/report.csv'),
    request('/login'),
    request('/assets/app.js', { headers: { Range: 'bytes=0-1' } }),
    request('https://cdn.example/assets/app.js'),
  ]) {
    assert.equal(await dispatchFetch(req), null, req.url);
  }
  assert.equal(fetches, 0);
});

test('install precaches shell/assets, prunes stale assets, skips HTML and takes over on first install', async () => {
  const index = shellHtml(
    'v1',
    '<link rel="stylesheet" href="/assets/index-abc.css"><link rel="stylesheet" href="/assets/missing.js">',
  );
  const routes = defaultRoutes({
    '/': () => html(index),
    '/assets/missing.js': () => html(shellHtml('fallback')),
  });
  const fetchImpl = routeFetcher(routes);
  const { policy, cacheStorage, skipped, postedMessages, dispatchLifecycle } =
    loadServiceWorker(fetchImpl);

  // Seed a stale hashed asset in the current version's asset cache to verify prune on install.
  const assetCache = await cacheStorage.open(policy.ASSET_CACHE);
  await assetCache.put(`${ORIGIN}/assets/stale-old.js`, js('old'));

  await dispatchLifecycle('install');
  assert.deepEqual(skipped, [true]);
  assert.deepEqual(postedMessages, []);
  assert.ok(cacheStorage.caches.get(policy.SHELL_CACHE).entries.has(`${ORIGIN}/`));
  assert.equal(cacheStorage.caches.get(policy.SHELL_CACHE).entries.has(`${ORIGIN}/index.html`), false);
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/offline.html`));
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/assets/index-abc.js`));
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/assets/index-abc.css`));
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/manifest.webmanifest`));
  assert.equal(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/assets/missing.js`), false);
  assert.equal(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/assets/stale-old.js`), false);
});

test('install does not skipWaiting on update; activate cleans old caches after old clients close', async () => {
  const fetchImpl = routeFetcher(defaultRoutes());
  const worker = loadServiceWorker(fetchImpl, { active: {} });
  const oldCache = await worker.cacheStorage.open(`${worker.policy.CACHE_PREFIX}shell-old`);
  await oldCache.put(`${ORIGIN}/`, html(shellHtml('old')));
  const otherCache = await worker.cacheStorage.open('other-app-cache');
  await otherCache.put(`${ORIGIN}/x`, js('x'));

  await worker.dispatchLifecycle('install');
  assert.deepEqual(worker.skipped, []);
  assert.equal(worker.postedMessages.length, 1);
  assert.equal(worker.postedMessages[0].type, 'SW_UPDATE_AVAILABLE');
  assert.equal(worker.postedMessages[0].version, worker.policy.CACHE_VERSION);
  assert.equal(worker.matchAllOptions.length, 1);
  assert.equal(worker.matchAllOptions[0].type, 'window');
  assert.equal(worker.matchAllOptions[0].includeUncontrolled, true);
  assert.ok(await worker.cacheStorage.open(`${worker.policy.CACHE_PREFIX}shell-old`));
  assert.ok(worker.cacheStorage.caches.has(worker.policy.SHELL_CACHE));
  assert.ok(worker.cacheStorage.caches.has(worker.policy.ASSET_CACHE));

  await worker.dispatchLifecycle('activate');
  assert.deepEqual((await worker.cacheStorage.keys()).sort(), [
    worker.policy.ASSET_CACHE,
    'other-app-cache',
    worker.policy.SHELL_CACHE,
  ].sort());
  assert.deepEqual(worker.claimed, [true]);
});

test('message handler skips waiting only for SKIP_WAITING and answers version requests', async () => {
  const { policy, skipped, dispatchMessage, postedMessages } = loadServiceWorker(
    routeFetcher(defaultRoutes()),
    { active: {} },
  );
  await dispatchMessage({ type: 'SOMETHING_ELSE' });
  await dispatchMessage(null);
  const replies = [];
  await dispatchMessage(
    { type: 'GET_VERSION' },
    { ports: [{ postMessage: (message) => replies.push(message) }] },
  );
  assert.equal(replies.length, 1);
  assert.equal(replies[0].type, 'SW_VERSION');
  assert.equal(replies[0].version, policy.CACHE_VERSION);
  await dispatchMessage({ type: 'SKIP_WAITING' });
  assert.deepEqual(skipped, [true]);
  assert.deepEqual(postedMessages, []);
});

test('static assets are cache-first; manifest is network-first; no-store is never cached', async () => {
  const routes = defaultRoutes({
    '/assets/no-store.js': () => js('secret', { 'cache-control': 'no-store' }),
    '/manifest.webmanifest': () => json({ name: 'Wealth Tracker', short_name: 'v1' }),
  });
  const fetchImpl = routeFetcher(routes);
  const { policy, cacheStorage, dispatchLifecycle, dispatchFetch } = loadServiceWorker(fetchImpl);
  await dispatchLifecycle('install');

  const first = await dispatchFetch(request('/assets/index-abc.js'));
  assert.equal(await first.text(), 'console.log("app")');
  const callsAfterFirst = fetchImpl.calls.length;
  routes['/assets/index-abc.js'] = () => js('console.log("changed")');
  const cached = await dispatchFetch(request('/assets/index-abc.js'));
  assert.equal(await cached.text(), 'console.log("app")');
  assert.equal(fetchImpl.calls.length, callsAfterFirst);

  routes['/manifest.webmanifest'] = () => json({ name: 'Wealth Tracker', short_name: 'v2' });
  const updated = await dispatchFetch(request('/manifest.webmanifest'));
  assert.equal((await updated.json()).short_name, 'v2');
  fetchImpl.online = false;
  const manifestOffline = await dispatchFetch(request('/manifest.webmanifest'));
  assert.equal((await manifestOffline.json()).short_name, 'v2');
  fetchImpl.online = true;

  const secret = await dispatchFetch(request('/assets/no-store.js'));
  assert.equal(await secret.text(), 'secret');
  assert.equal(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/assets/no-store.js`), false);
  fetchImpl.online = false;
  await assert.rejects(dispatchFetch(request('/assets/no-store.js')));
});

test('navigation is network-first, updates the shell, normalizes index.html and falls back offline', async () => {
  let shell = shellHtml('v1');
  const routes = defaultRoutes({
    '/loans': () => html(shell),
    '/index.html': () => html(shell),
    '/offline.html': () => html('<h1>Offline page</h1>'),
  });
  const fetchImpl = routeFetcher(routes);
  const { policy, cacheStorage, dispatchLifecycle, dispatchFetch } = loadServiceWorker(fetchImpl);
  await dispatchLifecycle('install');
  assert.deepEqual(
    [...cacheStorage.caches.get(policy.SHELL_CACHE).entries.keys()],
    [`${ORIGIN}/`],
  );

  shell = shellHtml('v2');
  const onlineNav = await dispatchFetch(request('/loans', { mode: 'navigate' }));
  assert.equal(await onlineNav.text(), shell);
  assert.equal(
    await (await cacheStorage.open(policy.SHELL_CACHE).then((c) => c.match(`${ORIGIN}/`))).text(),
    shell,
  );

  shell = shellHtml('v3');
  const indexNav = await dispatchFetch(request('/index.html', { mode: 'navigate' }));
  assert.equal(await indexNav.text(), shell);
  assert.deepEqual(
    [...cacheStorage.caches.get(policy.SHELL_CACHE).entries.keys()],
    [`${ORIGIN}/`],
  );

  fetchImpl.online = false;
  const offlineNav = await dispatchFetch(request('/assets', { mode: 'navigate' }));
  assert.equal(await offlineNav.text(), shell);
});

test('navigation never poisons the shell cache with offline/error/sensitive responses', async () => {
  const routes = defaultRoutes({
    '/offline.html': () => html('<h1>Offline page</h1>'),
    '/maintenance': () => html('<h1>Maintenance</h1>', { 'cache-control': 'no-cache' }),
    '/reset-password': () =>
      html(shellHtml('reset'), { 'cache-control': 'no-store' }),
    '/login': () => html(shellHtml('login-without-header')),
  });
  const fetchImpl = routeFetcher(routes);
  const { policy, cacheStorage, dispatchLifecycle, dispatchFetch } = loadServiceWorker(fetchImpl);
  await dispatchLifecycle('install');
  const initialShell = await (await cacheStorage.open(policy.SHELL_CACHE).then((c) => c.match(`${ORIGIN}/`))).text();
  assert.equal(initialShell, shellHtml('v1'));

  const offlineRes = await dispatchFetch(request('/offline.html', { mode: 'navigate' }));
  assert.equal(await offlineRes.text(), '<h1>Offline page</h1>');
  const maintenance = await dispatchFetch(request('/maintenance', { mode: 'navigate' }));
  assert.equal(await maintenance.text(), '<h1>Maintenance</h1>');
  const reset = await dispatchFetch(request('/reset-password?token=secret-token', { mode: 'navigate' }));
  assert.equal(await reset.text(), shellHtml('reset'));
  const login = await dispatchFetch(request('/login', { mode: 'navigate' }));
  assert.equal(await login.text(), shellHtml('login-without-header'));

  const shellCache = cacheStorage.caches.get(policy.SHELL_CACHE);
  assert.deepEqual([...shellCache.entries.keys()], [`${ORIGIN}/`]);
  const stored = await shellCache.match(`${ORIGIN}/`);
  assert.equal(await stored.text(), initialShell);
  for (const key of shellCache.entries.keys()) {
    assert.equal(key.includes('secret-token'), false);
  }
});

test('navigation falls back to offline.html then a minimal no-store response when shell is unavailable', async () => {
  const offlineOnly = loadServiceWorker(async () => {
    throw new TypeError('Failed to fetch');
  });
  const assetCache = await offlineOnly.cacheStorage.open(offlineOnly.policy.ASSET_CACHE);
  await assetCache.put(`${ORIGIN}/offline.html`, html('<h1>Offline page</h1>'));
  const offlinePage = await offlineOnly.dispatchFetch(
    request('/notification-settings', { mode: 'navigate' }),
  );
  assert.equal(await offlinePage.text(), '<h1>Offline page</h1>');

  const empty = loadServiceWorker(async () => {
    throw new TypeError('Failed to fetch');
  });
  const synthetic = await empty.dispatchFetch(request('/whatever', { mode: 'navigate' }));
  assert.equal(synthetic.status, 503);
  assert.equal(synthetic.headers.get('cache-control'), 'no-store');
  assert.match(await synthetic.text(), /You are offline/);
});

test('subpath scope caches precache assets under the scope and handles offline navigation', async () => {
  const base = `${ORIGIN}/app/`;
  const appIndex = shellHtml('app', '<link rel="stylesheet" href="/app/assets/app.css">').replace(
    'src="/assets/index-abc.js"',
    'src="/app/assets/index-abc.js"',
  );
  const routes = {
    '/app/': () => html(appIndex),
    '/app/offline.html': () => html('<h1>App offline</h1>'),
    '/app/manifest.webmanifest': () => json({ name: 'Wealth Tracker' }),
    '/app/assets/index-abc.js': () => js('console.log("app")'),
    '/app/assets/app.css': () => css('body{}'),
  };
  const fetchImpl = routeFetcher(routes);
  const { policy, cacheStorage, dispatchLifecycle, dispatchFetch } = loadServiceWorker(fetchImpl, {
    scope: base,
    scriptUrl: `${ORIGIN}/app/sw.js`,
  });
  await dispatchLifecycle('install');
  assert.ok(cacheStorage.caches.get(policy.SHELL_CACHE).entries.has(base));
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/app/assets/index-abc.js`));
  assert.ok(cacheStorage.caches.get(policy.ASSET_CACHE).entries.has(`${ORIGIN}/app/offline.html`));

  const asset = await dispatchFetch(request(`${ORIGIN}/app/assets/index-abc.js`));
  assert.equal(await asset.text(), 'console.log("app")');
  assert.equal(await dispatchFetch(request(`${ORIGIN}/app/api/v1/networth`)), null);
  assert.equal(await dispatchFetch(request(`${ORIGIN}/app/robots.txt`)), null);
  assert.equal(await dispatchFetch(request(`${ORIGIN}/api/v1/networth`)), null);

  fetchImpl.online = false;
  const offlineNav = await dispatchFetch(request(`${ORIGIN}/app/assets`, { mode: 'navigate' }));
  assert.equal(await offlineNav.text(), appIndex);
});

test('activate removes only old wealth-tracker caches and claims clients', async () => {
  const { policy, cacheStorage, claimed, dispatchLifecycle } = loadServiceWorker(async () => {
    throw new TypeError('Failed to fetch');
  });
  await dispatchLifecycle('activate');
  const oldCache = await cacheStorage.open(`${policy.CACHE_PREFIX}shell-v0`);
  await oldCache.put(`${ORIGIN}/old`, js('old'));
  const currentShell = await cacheStorage.open(policy.SHELL_CACHE);
  await currentShell.put(`${ORIGIN}/`, html('current'));
  const otherAppCache = await cacheStorage.open('other-app-cache');
  await otherAppCache.put(`${ORIGIN}/other`, js('other'));

  await dispatchLifecycle('activate');
  assert.deepEqual(await cacheStorage.keys(), [policy.SHELL_CACHE, 'other-app-cache']);
  assert.deepEqual(claimed, [true, true]);
});
