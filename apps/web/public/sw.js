/*
 * Wealth Tracker service worker (classic script, plain JS, no build step).
 *
 * Offline scope is intentionally narrow: cache the built app shell, manifest, icons,
 * offline page and hashed static assets only. Never cache API/MCP/auth/health/ready responses,
 * arbitrary same-origin responses, non-GET/range/authorized/cross-origin requests or any
 * response marked Cache-Control: no-store/private (or Vary: Cookie/Authorization/*).
 * Update installs stay waiting and post SW_UPDATE_AVAILABLE to open pages; the page posts
 * SKIP_WAITING only when the person chooses to reload.
 *
 * CACHE_VERSION is stamped at build time by scripts/stamp-service-worker.mjs with a content
 * hash of the built dist (including this template), so a new build produces a new sw.js and
 * new caches.
 */
'use strict';

const CACHE_PREFIX = 'wealth-tracker-';
const CACHE_VERSION = '__WT_BUILD_VERSION__';
const SHELL_CACHE = `${CACHE_PREFIX}shell-${CACHE_VERSION}`;
const ASSET_CACHE = `${CACHE_PREFIX}assets-${CACHE_VERSION}`;

const PRECACHE_PATHS = [
  'manifest.webmanifest',
  'offline.html',
  'icons/icon.svg',
  'icons/icon-192.png',
  'icons/icon-512.png',
  'icons/icon-maskable-512.png',
  'icons/apple-touch-icon.png',
  'icons/favicon-32.png',
];

const EXCLUDED_EXACT_PATHS = new Set([
  '/api',
  '/mcp',
  '/health',
  '/ready',
  '/ready/',
  '/oauth',
  '/.well-known',
  '/openapi.json',
  '/docs',
  '/redoc',
]);

const EXCLUDED_PREFIXES = [
  '/api/',
  '/mcp/',
  '/oauth/',
  '/.well-known/',
  '/docs/',
  '/redoc/',
];

// Sensitive shell routes keep Cache-Control: no-store from the backend; never update the
// cached shell from them even if a proxy/backend misconfiguration drops that header.
const SENSITIVE_SHELL_PATHS = new Set([
  '/login',
  '/register',
  '/forgot-password',
  '/reset-password',
  '/accept-invite',
  '/oauth/consent',
]);

function currentBaseUrl() {
  const locationHref =
    self && self.location && self.location.href ? self.location.href : 'http://localhost/sw.js';
  let scope = null;
  if (self && self.registration && typeof self.registration.scope === 'string') {
    try {
      scope = new URL(self.registration.scope, locationHref);
    } catch {
      scope = null;
    }
  }
  if (scope) {
    if (!scope.pathname.endsWith('/')) scope.pathname = `${scope.pathname}/`;
    return scope.href;
  }
  return new URL('./', locationHref).href;
}

function normalizePathSegments(pathname) {
  if (typeof pathname !== 'string' || !pathname.startsWith('/')) return null;
  const segments = [];
  for (const segment of pathname.split('/')) {
    if (segment === '' || segment === '.') continue;
    if (segment === '..') {
      if (segments.length === 0) return null;
      segments.pop();
    } else {
      segments.push(segment);
    }
  }
  return `/${segments.join('/')}`;
}

function decodePathnameSafely(pathname) {
  if (typeof pathname !== 'string' || !pathname.startsWith('/')) return null;
  let decoded = pathname;
  for (let i = 0; i < 3; i += 1) {
    // Reject encoded path separators/backslashes and control characters at every layer,
    // including double-encoded forms, instead of letting them reach cache/exclusion checks.
    if (/%2f|%5c/i.test(decoded)) return null;
    if (decoded.includes('\\') || /[\u0000-\u001f\u007f]/.test(decoded)) return null;
    let next;
    try {
      next = decodeURIComponent(decoded);
    } catch {
      return null;
    }
    if (next === decoded) break;
    decoded = next;
  }
  if (
    decoded.includes('\\') ||
    /[\u0000-\u001f\u007f]/.test(decoded) ||
    /%2f|%5c/i.test(decoded)
  ) {
    return null;
  }
  return decoded;
}

/**
 * Return an app-relative canonical pathname ("/api/v1/x", "/assets/app.js", "/") for a
 * URL inside the worker scope, or null for cross-origin/outside-scope/malformed/encoded-
 * separator inputs. Literal and percent-encoded dot segments are normalized after decoding.
 */
function canonicalAppPath(inputUrl, baseUrlOverride) {
  let base;
  try {
    base = new URL(baseUrlOverride || currentBaseUrl());
  } catch {
    return null;
  }
  if (base.protocol !== 'http:' && base.protocol !== 'https:') return null;
  let url;
  try {
    url = new URL(String(inputUrl), base);
  } catch {
    return null;
  }
  if (url.origin !== base.origin) return null;
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
  const basePath = normalizePathSegments(base.pathname);
  const decodedPath = decodePathnameSafely(url.pathname);
  if (basePath === null || decodedPath === null) return null;
  const normalizedPath = normalizePathSegments(decodedPath);
  if (normalizedPath === null) return null;
  if (basePath === '/') return normalizedPath;
  if (normalizedPath === basePath) return '/';
  if (!normalizedPath.startsWith(`${basePath}/`)) return null;
  return normalizedPath.slice(basePath.length);
}

function isExcludedPath(canonicalPath) {
  if (typeof canonicalPath !== 'string' || !canonicalPath.startsWith('/')) return true;
  if (EXCLUDED_EXACT_PATHS.has(canonicalPath)) return true;
  if (EXCLUDED_PREFIXES.some((prefix) => canonicalPath.startsWith(prefix))) return true;
  return false;
}

function isServiceWorkerPath(canonicalPath) {
  return typeof canonicalPath === 'string' && canonicalPath.endsWith('/sw.js');
}

function isShellPath(canonicalPath) {
  return canonicalPath === '/' || canonicalPath === '/index.html';
}

function isOfflinePagePath(canonicalPath) {
  return canonicalPath === '/offline.html';
}

function isManifestPath(canonicalPath) {
  return canonicalPath === '/manifest.webmanifest';
}

function isSensitiveShellPath(canonicalPath) {
  return typeof canonicalPath === 'string' && SENSITIVE_SHELL_PATHS.has(canonicalPath);
}

function isCacheableStaticPath(canonicalPath) {
  if (typeof canonicalPath !== 'string' || !canonicalPath.startsWith('/')) return false;
  if (isExcludedPath(canonicalPath) || isServiceWorkerPath(canonicalPath)) return false;
  if (isManifestPath(canonicalPath) || isOfflinePagePath(canonicalPath)) return true;
  if (/\.html?$/i.test(canonicalPath)) return false;
  if (canonicalPath.startsWith('/assets/')) return canonicalPath.length > '/assets/'.length;
  if (canonicalPath.startsWith('/icons/')) return canonicalPath.length > '/icons/'.length;
  return false;
}

function isCacheableResponse(response) {
  if (!response || response.status !== 200 || response.ok === false) return false;
  if (response.type && response.type !== 'basic' && response.type !== 'default') return false;
  const headers = response.headers;
  if (!headers || typeof headers.get !== 'function') return false;
  const cacheControl = (headers.get('cache-control') || '').toLowerCase();
  if (cacheControl.includes('no-store')) return false;
  if (/(?:^|[,\s])private(?:$|[,\s=])/.test(cacheControl)) return false;
  // Browsers do not expose Set-Cookie on fetch Response headers; this check is
  // defense-in-depth only. Backend Cache-Control: no-store/private is authoritative.
  if (headers.has('set-cookie')) return false;
  const varyTokens = (headers.get('vary') || '')
    .split(',')
    .map((token) => token.trim().toLowerCase())
    .filter(Boolean);
  if (
    varyTokens.includes('*') ||
    varyTokens.includes('cookie') ||
    varyTokens.includes('authorization')
  ) {
    return false;
  }
  return true;
}

function isHtmlResponse(response) {
  if (!response || !response.headers || typeof response.headers.get !== 'function') return false;
  return (response.headers.get('content-type') || '').toLowerCase().includes('text/html');
}

function looksLikeAppShellHtml(html) {
  const text = String(html || '');
  return (
    /<div\b[^>]*\bid\s*=\s*["']root["'][^>]*>/i.test(text) &&
    /<script\b[^>]*\btype\s*=\s*["']module["'][^>]*>/i.test(text)
  );
}

function getAttribute(attributes, name) {
  const pattern = new RegExp(
    `(?:^|\\s)${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s"'=<>\\x60]+))`,
    'i',
  );
  const match = pattern.exec(attributes);
  return match ? match[1] || match[2] || match[3] || '' : '';
}

function extractShellAssetUrls(html, baseUrl) {
  let base;
  try {
    base = new URL(baseUrl);
  } catch {
    return [];
  }
  const urls = [];
  const seen = new Set();
  const tagPattern = /<(script|link)\b([^>]*)>/gi;
  let match;
  while ((match = tagPattern.exec(String(html || ''))) !== null) {
    const tagName = match[1].toLowerCase();
    const attributes = match[2];
    if (tagName === 'link') {
      const rels = getAttribute(attributes, 'rel')
        .toLowerCase()
        .split(/\s+/)
        .filter(Boolean);
      const allowedRels = new Set([
        'stylesheet',
        'modulepreload',
        'preload',
        'icon',
        'apple-touch-icon',
        'manifest',
        'mask-icon',
      ]);
      if (!rels.some((rel) => allowedRels.has(rel))) continue;
    }
    const value = (tagName === 'script' ? getAttribute(attributes, 'src') : getAttribute(attributes, 'href')).trim();
    if (!value) continue;
    if (/^(?:data|blob|javascript):/i.test(value)) continue;
    let url;
    try {
      url = new URL(value, base);
    } catch {
      continue;
    }
    const canonical = canonicalAppPath(url.href, base.href);
    if (canonical === null) continue;
    if (isExcludedPath(canonical) || isServiceWorkerPath(canonical)) continue;
    if (/\.html?$/i.test(canonical)) continue;
    if (!isCacheableStaticPath(canonical) || isOfflinePagePath(canonical)) continue;
    if (seen.has(url.href)) continue;
    seen.add(url.href);
    urls.push(url.href);
  }
  return urls;
}

function requestCanonicalPath(request) {
  if (!request || typeof request !== 'object') return null;
  if (request.method !== 'GET') return null;
  const headers = request.headers;
  if (headers && typeof headers.has === 'function') {
    if (headers.has('range') || headers.has('authorization')) return null;
  }
  const canonical = canonicalAppPath(request.url);
  if (canonical === null) return null;
  if (isExcludedPath(canonical) || isServiceWorkerPath(canonical)) return null;
  return canonical;
}

function shouldHandleRequest(request) {
  return requestCanonicalPath(request) !== null;
}

async function matchAcrossCaches(request) {
  for (const cacheName of [SHELL_CACHE, ASSET_CACHE]) {
    const cache = await caches.open(cacheName);
    const match = await cache.match(request);
    if (match) return match;
  }
  return undefined;
}

async function putCacheResponse(cacheName, key, response) {
  try {
    const cache = await caches.open(cacheName);
    await cache.put(key, response.clone());
  } catch {
    // Storage quota/serialization failures must never break a network response.
  }
}

function syntheticOfflineResponse() {
  return new Response(
    '<!doctype html><html lang="en"><head><meta charset="UTF-8">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1.0">' +
      '<title>Offline · Wealth Tracker</title></head><body>' +
      '<h1>You are offline</h1><p>Reconnect and try again.</p></body></html>',
    {
      status: 503,
      headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
    },
  );
}

async function precacheShell() {
  const baseUrl = new URL(currentBaseUrl());
  const shellUrl = baseUrl.href;
  const indexResponse = await fetch(
    new Request(shellUrl, { cache: 'reload', credentials: 'same-origin' }),
  );
  if (!indexResponse.ok) {
    throw new Error(`App shell fetch failed (${indexResponse.status})`);
  }
  const html = await indexResponse.clone().text();

  if (isCacheableResponse(indexResponse) && looksLikeAppShellHtml(html)) {
    const shellCache = await caches.open(SHELL_CACHE);
    await shellCache.put(shellUrl, indexResponse.clone());
  }

  const assetUrls = new Set(PRECACHE_PATHS.map((path) => new URL(path, baseUrl).href));
  for (const assetUrl of extractShellAssetUrls(html, baseUrl.href)) assetUrls.add(assetUrl);
  const currentAssetUrls = new Set(Array.from(assetUrls).map((assetUrl) => new URL(assetUrl).href));

  await Promise.all(
    Array.from(assetUrls).map(async (assetUrl) => {
      const canonical = canonicalAppPath(assetUrl, baseUrl.href);
      if (canonical === null) return;
      try {
        const response = await fetch(
          new Request(assetUrl, { cache: 'reload', credentials: 'same-origin' }),
        );
        if (!isCacheableResponse(response)) return;
        if (isOfflinePagePath(canonical)) {
          if (!isHtmlResponse(response)) return;
          const text = await response.clone().text();
          if (looksLikeAppShellHtml(text)) return;
        } else if (isHtmlResponse(response)) {
          return;
        }
        await putCacheResponse(ASSET_CACHE, assetUrl, response);
      } catch {
        // Missing optional static files should not block installing the worker.
      }
    }),
  );

  // Prune stale hashed assets from this version's cache; older version caches stay intact
  // until activation (which only happens after old clients are done on updates).
  try {
    const assetCache = await caches.open(ASSET_CACHE);
    const entries = await assetCache.keys();
    await Promise.all(
      entries.map(async (entry) => {
        const canonical = canonicalAppPath(entry.url, baseUrl.href);
        if (
          canonical &&
          canonical.startsWith('/assets/') &&
          !currentAssetUrls.has(new URL(entry.url).href)
        ) {
          await assetCache.delete(entry);
        }
      }),
    );
  } catch {
    // Best-effort cleanup.
  }
}

async function announceUpdateToClients() {
  if (!self.clients || typeof self.clients.matchAll !== 'function') return;
  try {
    const clientList = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    await Promise.all(
      clientList.map(async (client) => {
        if (client && typeof client.postMessage === 'function') {
          try {
            client.postMessage({ type: 'SW_UPDATE_AVAILABLE', version: CACHE_VERSION });
          } catch {
            // Best effort: a page may have navigated away while we were notifying.
          }
        }
      }),
    );
  } catch {
    // Announcing the update is best-effort; activation still waits for old clients to close.
  }
}

function handleMessageEvent(event) {
  const data = event && event.data;
  if (!data || typeof data.type !== 'string') return;
  if (data.type === 'GET_VERSION') {
    const reply = { type: 'SW_VERSION', version: CACHE_VERSION };
    const port = event.ports && event.ports[0];
    if (port && typeof port.postMessage === 'function') {
      port.postMessage(reply);
      return;
    }
    const source = event.source;
    if (source && typeof source.postMessage === 'function') {
      try {
        source.postMessage(reply);
      } catch {
        // Version lookup is best-effort.
      }
    }
    return;
  }
  if (data.type !== 'SKIP_WAITING') return;
  if (typeof self.skipWaiting !== 'function') return;
  const result = self.skipWaiting();
  if (event && typeof event.waitUntil === 'function') {
    event.waitUntil(Promise.resolve(result));
  }
}

async function installServiceWorker() {
  const isFirstInstall = !(self.registration && self.registration.active);
  await precacheShell();
  // First install can take over immediately. Updates stay waiting until old clients close
  // so old pages never lose their assets; clients.claim() during activation is safe then.
  if (isFirstInstall) {
    if (self.skipWaiting) await self.skipWaiting();
    return;
  }
  // Tell open pages that a new version is ready and waiting for their Reload action.
  await announceUpdateToClients();
}

async function activateServiceWorker() {
  const keys = await caches.keys();
  const current = new Set([SHELL_CACHE, ASSET_CACHE]);
  await Promise.all(
    keys
      .filter((key) => key.startsWith(CACHE_PREFIX) && !current.has(key))
      .map((key) => caches.delete(key)),
  );
  if (self.clients && typeof self.clients.claim === 'function') {
    await self.clients.claim();
  }
}

async function handleNavigation(request, canonicalPath) {
  const baseUrl = new URL(currentBaseUrl());
  const shellUrl = baseUrl.href;
  const offlineUrl = new URL('offline.html', baseUrl).href;
  let canonical = canonicalPath;
  if (canonical === undefined) canonical = canonicalAppPath(request.url);

  if (canonical !== null && isOfflinePagePath(canonical)) {
    const cachedOffline = await matchAcrossCaches(offlineUrl);
    if (cachedOffline) return cachedOffline;
    try {
      return await fetch(request);
    } catch {
      return syntheticOfflineResponse();
    }
  }

  try {
    const response = await fetch(request);
    if (
      canonical !== null &&
      canonical !== undefined &&
      response &&
      response.status === 200 &&
      isHtmlResponse(response) &&
      isCacheableResponse(response) &&
      !isExcludedPath(canonical) &&
      !isServiceWorkerPath(canonical) &&
      !isOfflinePagePath(canonical) &&
      !isSensitiveShellPath(canonical)
    ) {
      try {
        const text = await response.clone().text();
        if (looksLikeAppShellHtml(text)) {
          await putCacheResponse(SHELL_CACHE, shellUrl, response);
        }
      } catch {
        // Never poison the shell cache with unreadable/non-shell HTML.
      }
    }
    return response;
  } catch {
    const shellCache = await caches.open(SHELL_CACHE);
    const cachedShell = await shellCache.match(shellUrl);
    if (cachedShell) return cachedShell;
    const cachedOffline = await matchAcrossCaches(offlineUrl);
    if (cachedOffline) return cachedOffline;
    return syntheticOfflineResponse();
  }
}

async function handleStatic(request, canonicalPath) {
  let canonical = canonicalPath;
  if (canonical === undefined) canonical = canonicalAppPath(request.url);
  if (canonical === null || !isCacheableStaticPath(canonical)) {
    return fetch(request);
  }

  if (isManifestPath(canonical)) {
    try {
      const response = await fetch(request);
      if (isCacheableResponse(response) && !isHtmlResponse(response)) {
        await putCacheResponse(ASSET_CACHE, request, response);
      }
      return response;
    } catch (error) {
      const cached = await matchAcrossCaches(request);
      if (cached) return cached;
      throw error;
    }
  }

  const cached = await matchAcrossCaches(request);
  if (cached) return cached;

  const response = await fetch(request);
  if (isCacheableResponse(response) && !isHtmlResponse(response)) {
    await putCacheResponse(ASSET_CACHE, request, response);
  }
  return response;
}

function handleFetchEvent(event) {
  const request = event.request;
  const canonical = requestCanonicalPath(request);
  if (canonical === null) return;

  if (request.mode === 'navigate' || isShellPath(canonical)) {
    event.respondWith(handleNavigation(request, canonical));
    return;
  }
  if (isCacheableStaticPath(canonical)) {
    event.respondWith(handleStatic(request, canonical));
    return;
  }
  // All other same-origin GETs are left to the browser (network only, never cached).
}

if (typeof self !== 'undefined') {
  self.__wtSwPolicy = {
    CACHE_PREFIX,
    CACHE_VERSION,
    SHELL_CACHE,
    ASSET_CACHE,
    PRECACHE_PATHS,
    canonicalAppPath,
    isExcludedPath,
    isCacheableStaticPath,
    isShellPath,
    isOfflinePagePath,
    isManifestPath,
    isSensitiveShellPath,
    requestCanonicalPath,
    isCacheableResponse,
    isHtmlResponse,
    looksLikeAppShellHtml,
    extractShellAssetUrls,
    shouldHandleRequest,
    currentBaseUrl,
    handleNavigation,
    handleStatic,
    announceUpdateToClients,
    handleMessageEvent,
  };
  if (typeof self.addEventListener === 'function') {
    self.addEventListener('install', (event) => {
      event.waitUntil(installServiceWorker());
    });
    self.addEventListener('activate', (event) => {
      event.waitUntil(activateServiceWorker());
    });
    self.addEventListener('fetch', handleFetchEvent);
    self.addEventListener('message', handleMessageEvent);
  }
}
