import { readFileSync } from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  applyTheme,
  parseThemeMode,
  readThemeMode,
  resolveTheme,
  THEME_COLOR_DARK,
  THEME_COLOR_LIGHT,
  THEME_MODES,
  THEME_STORAGE_KEY,
  themeColorFor,
  writeThemeMode,
} from '../src/theme.ts';

function memoryStorage(initial = {}) {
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

function fakeRoot() {
  const attrs = new Map();
  return {
    style: { colorScheme: '' },
    setAttribute(name, value) {
      attrs.set(name, value);
    },
    getAttribute(name) {
      return attrs.get(name) ?? null;
    },
  };
}

function fakeMeta() {
  const attrs = new Map();
  return {
    setAttribute(name, value) {
      attrs.set(name, value);
    },
    getAttribute(name) {
      return attrs.get(name) ?? null;
    },
  };
}

function luminance(hex) {
  const channels = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
  const linear = channels.map((value) =>
    value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrast(foreground, background) {
  const first = luminance(foreground);
  const second = luminance(background);
  return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}

test('theme mode parsing defaults unknown values to system', () => {
  assert.deepEqual([...THEME_MODES], ['system', 'light', 'dark']);
  assert.equal(parseThemeMode('system'), 'system');
  assert.equal(parseThemeMode('light'), 'light');
  assert.equal(parseThemeMode('dark'), 'dark');
  assert.equal(parseThemeMode('sepia'), 'system');
  assert.equal(parseThemeMode(null), 'system');
  assert.equal(parseThemeMode(undefined), 'system');
});

test('readThemeMode and writeThemeMode are storage-safe', () => {
  const storage = memoryStorage();
  assert.equal(readThemeMode(storage), 'system');

  writeThemeMode('dark', storage);
  assert.equal(storage.getItem(THEME_STORAGE_KEY), 'dark');
  assert.equal(readThemeMode(storage), 'dark');

  writeThemeMode('light', storage);
  assert.equal(readThemeMode(storage), 'light');

  const invalid = memoryStorage({ [THEME_STORAGE_KEY]: 'invalid' });
  assert.equal(readThemeMode(invalid), 'system');

  const throwing = {
    getItem() {
      throw new Error('blocked');
    },
    setItem() {
      throw new Error('quota');
    },
  };
  assert.equal(readThemeMode(throwing), 'system');
  assert.doesNotThrow(() => writeThemeMode('dark', throwing));
  assert.equal(readThemeMode(null), 'system');
  assert.doesNotThrow(() => writeThemeMode('dark', null));
});

test('resolveTheme and themeColorFor handle system, light, and dark modes', () => {
  assert.equal(resolveTheme('system', true), 'dark');
  assert.equal(resolveTheme('system', false), 'light');
  assert.equal(resolveTheme('light', true), 'light');
  assert.equal(resolveTheme('dark', false), 'dark');

  assert.equal(themeColorFor('dark'), THEME_COLOR_DARK);
  assert.equal(themeColorFor('light'), THEME_COLOR_LIGHT);
});

test('applyTheme sets data-theme, colorScheme, and theme-color meta tag', () => {
  const root = fakeRoot();
  const meta = fakeMeta();

  const resolvedDark = applyTheme('dark', { root, meta, prefersDark: false });
  assert.equal(resolvedDark, 'dark');
  assert.equal(root.getAttribute('data-theme'), 'dark');
  assert.equal(root.style.colorScheme, 'dark');
  assert.equal(meta.getAttribute('content'), THEME_COLOR_DARK);

  const resolvedLight = applyTheme('light', { root, meta, prefersDark: true });
  assert.equal(resolvedLight, 'light');
  assert.equal(root.getAttribute('data-theme'), 'light');
  assert.equal(root.style.colorScheme, 'light');
  assert.equal(meta.getAttribute('content'), THEME_COLOR_LIGHT);

  const resolvedSystemDark = applyTheme('system', { root, meta, prefersDark: true });
  assert.equal(resolvedSystemDark, 'dark');
  assert.equal(root.getAttribute('data-theme'), 'dark');
  assert.equal(meta.getAttribute('content'), THEME_COLOR_DARK);
});

test('dark mode design tokens meet WCAG AA text and 1.4.11 control contrast', () => {
  const css = readFileSync(new URL('../src/theme.css', import.meta.url), 'utf8');
  const darkBlock = css.match(/:root\[data-theme='dark'\]\s*\{([^}]*)\}/);
  assert.ok(darkBlock, 'missing :root[data-theme="dark"] block in theme.css');
  const block = darkBlock[1];

  function darkToken(name) {
    const match = block.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`));
    assert.ok(match, `missing dark mode token --${name}`);
    return match[1];
  }

  const surfaces = [
    darkToken('bg'),
    darkToken('surface'),
    darkToken('surface-soft'),
    darkToken('surface-raised'),
    darkToken('surface-overlay'),
  ];
  for (const surface of surfaces) {
    assert.ok(
      contrast(darkToken('text'), surface) >= 4.5,
      `dark --text on ${surface} is ${contrast(darkToken('text'), surface).toFixed(2)}:1`,
    );
    assert.ok(
      contrast(darkToken('muted'), surface) >= 4.5,
      `dark --muted on ${surface} is ${contrast(darkToken('muted'), surface).toFixed(2)}:1`,
    );
    assert.ok(
      contrast(darkToken('primary'), surface) >= 4.5,
      `dark --primary on ${surface} is ${contrast(darkToken('primary'), surface).toFixed(2)}:1`,
    );
    assert.ok(
      contrast(darkToken('border-control'), surface) >= 3,
      `dark --border-control on ${surface} is ${contrast(darkToken('border-control'), surface).toFixed(2)}:1`,
    );
  }
  assert.ok(
    contrast('#ffffff', darkToken('primary-fill')) >= 4.5,
    `white on dark --primary-fill is ${contrast('#ffffff', darkToken('primary-fill')).toFixed(2)}:1`,
  );
  assert.equal(darkToken('bg').toUpperCase(), THEME_COLOR_DARK.toUpperCase());
});

test('index.html has no inline script so strict CSP script-src self is preserved', () => {
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const inlineScripts = [...html.matchAll(/<script\b(?![^>]*\bsrc=)[^>]*>/gi)];
  assert.equal(inlineScripts.length, 0, 'index.html must not contain inline <script> tags');
});
