import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const publicDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../public');
const manifestPath = path.join(publicDir, 'manifest.webmanifest');
const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));

function publicFile(relativePath, label) {
  assert.equal(typeof relativePath, 'string', `${label} path must be a string`);
  assert.ok(relativePath.length > 0, `${label} path must not be empty`);
  const resolved = path.resolve(publicDir, relativePath);
  assert.ok(
    resolved.startsWith(`${publicDir}${path.sep}`),
    `${label} must stay inside public/: ${relativePath}`,
  );
  assert.ok(existsSync(resolved), `${label} file is missing: ${relativePath}`);
  assert.ok(statSync(resolved).isFile(), `${label} is not a file: ${relativePath}`);
  return resolved;
}

function assertRelativeUrl(value, label) {
  assert.equal(typeof value, 'string', `${label} must be a string`);
  assert.ok(value.length > 0, `${label} must not be empty`);
  assert.ok(!value.startsWith('/'), `${label} must be relative, not root-relative: ${value}`);
  assert.ok(
    !/^[a-z][a-z0-9+.-]*:/i.test(value) && !value.startsWith('//'),
    `${label} must not be an absolute URL: ${value}`,
  );
}

function pngDimensions(filePath, label) {
  const header = readFileSync(filePath).subarray(0, 24);
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  assert.ok(header.subarray(0, 8).equals(signature), `${label} is not a PNG: ${filePath}`);
  assert.equal(header.subarray(12, 16).toString('ascii'), 'IHDR', `${label} PNG is malformed`);
  return {
    width: header.readUInt32BE(16),
    height: header.readUInt32BE(20),
  };
}

function parseSizes(sizes, label) {
  assert.equal(typeof sizes, 'string', `${label} sizes must be a string`);
  const match = /^(\d+)x(\d+)$/.exec(sizes.trim());
  assert.ok(match, `${label} has invalid size token: ${sizes}`);
  return { width: Number(match[1]), height: Number(match[2]) };
}

test('manifest has the required installability metadata and relative scope', () => {
  for (const field of [
    'id',
    'name',
    'short_name',
    'description',
    'lang',
    'start_url',
    'scope',
    'display',
    'display_override',
    'orientation',
    'background_color',
    'theme_color',
    'icons',
    'shortcuts',
    'screenshots',
  ]) {
    assert.ok(
      manifest[field] !== undefined && manifest[field] !== null && manifest[field] !== '',
      `manifest.${field} is required`,
    );
  }

  assert.equal(manifest.name, 'Wealth Tracker');
  assert.equal(manifest.short_name, 'Wealth');
  assert.equal(manifest.lang, 'en-IN');
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.orientation, 'portrait');
  assert.deepEqual(manifest.display_override, ['standalone', 'minimal-ui']);
  assert.equal(manifest.theme_color, '#FFFFFF');
  assert.equal(manifest.background_color, '#FFFFFF');

  assert.equal(manifest.id, './');
  assert.equal(manifest.start_url, './');
  assert.equal(manifest.scope, './');
  assertRelativeUrl(manifest.id, 'manifest.id');
  assertRelativeUrl(manifest.start_url, 'manifest.start_url');
  assertRelativeUrl(manifest.scope, 'manifest.scope');
});

test('manifest icons include 192, 512 and maskable assets that exist', () => {
  assert.ok(Array.isArray(manifest.icons) && manifest.icons.length >= 4);

  const iconSizes = new Set();
  let hasMaskable = false;
  for (const icon of manifest.icons) {
    assert.ok(icon.src, 'icon.src is required');
    assertRelativeUrl(icon.src, `icon ${icon.src}`);
    const filePath = publicFile(icon.src, `icon ${icon.src}`);
    assert.ok(icon.type, `icon ${icon.src} type is required`);
    assert.ok(icon.sizes, `icon ${icon.src} sizes is required`);
    iconSizes.add(icon.sizes);

    const purposes = String(icon.purpose ?? 'any')
      .toLowerCase()
      .split(/\s+/)
      .filter(Boolean);
    if (purposes.includes('maskable')) {
      hasMaskable = true;
      assert.equal(icon.type, 'image/png', 'maskable icon must be a PNG');
      const dimensions = pngDimensions(filePath, `maskable icon ${icon.src}`);
      const declared = parseSizes(icon.sizes, `maskable icon ${icon.src}`);
      assert.deepEqual(dimensions, declared);
    }

    if (icon.type === 'image/png') {
      const dimensions = pngDimensions(filePath, `icon ${icon.src}`);
      const declared = parseSizes(icon.sizes, `icon ${icon.src}`);
      assert.deepEqual(dimensions, declared, `PNG dimensions must match sizes for ${icon.src}`);
    }
  }

  assert.ok(iconSizes.has('192x192'), 'manifest must include a 192x192 icon');
  assert.ok(iconSizes.has('512x512'), 'manifest must include a 512x512 icon');
  assert.ok(hasMaskable, 'manifest must include a maskable icon');
});

test('manifest shortcuts use relative URLs and existing icons', () => {
  assert.ok(Array.isArray(manifest.shortcuts) && manifest.shortcuts.length >= 2);
  const shortcutUrls = new Map();
  for (const shortcut of manifest.shortcuts) {
    assert.ok(shortcut.name, 'shortcut.name is required');
    assert.ok(shortcut.url, `shortcut ${shortcut.name} url is required`);
    assertRelativeUrl(shortcut.url, `shortcut ${shortcut.name} url`);
    shortcutUrls.set(shortcut.name, shortcut.url);

    assert.ok(
      Array.isArray(shortcut.icons) && shortcut.icons.length > 0,
      `shortcut ${shortcut.name} must include an icon`,
    );
    for (const icon of shortcut.icons) {
      const filePath = publicFile(icon.src, `shortcut ${shortcut.name} icon ${icon.src}`);
      assert.equal(icon.type, 'image/png');
      const dimensions = pngDimensions(filePath, `shortcut ${shortcut.name} icon ${icon.src}`);
      const declared = parseSizes(icon.sizes, `shortcut ${shortcut.name} icon ${icon.src}`);
      assert.deepEqual(dimensions, declared);
      assert.deepEqual(dimensions, { width: 96, height: 96 });
    }
  }

  assert.equal(shortcutUrls.get('Add asset'), './assets?new=1');
  assert.equal(shortcutUrls.get('Dashboard'), './');
});

test('manifest screenshots reference existing mobile and desktop PNGs', () => {
  assert.ok(Array.isArray(manifest.screenshots) && manifest.screenshots.length >= 2);
  const byFormFactor = new Map();

  for (const screenshot of manifest.screenshots) {
    assert.ok(screenshot.src, 'screenshot.src is required');
    assertRelativeUrl(screenshot.src, `screenshot ${screenshot.src}`);
    const filePath = publicFile(screenshot.src, `screenshot ${screenshot.src}`);
    assert.equal(screenshot.type, 'image/png');
    assert.ok(screenshot.label, `screenshot ${screenshot.src} label is required`);
    const dimensions = pngDimensions(filePath, `screenshot ${screenshot.src}`);
    const declared = parseSizes(screenshot.sizes, `screenshot ${screenshot.src}`);
    assert.deepEqual(dimensions, declared, `screenshot dimensions must match sizes for ${screenshot.src}`);
    byFormFactor.set(screenshot.form_factor, { ...screenshot, dimensions });
  }

  const narrow = byFormFactor.get('narrow');
  const wide = byFormFactor.get('wide');
  assert.ok(narrow, 'manifest must include a narrow screenshot');
  assert.ok(wide, 'manifest must include a wide screenshot');
  assert.deepEqual(narrow.dimensions, { width: 390, height: 844 });
  assert.deepEqual(wide.dimensions, { width: 1440, height: 900 });
});

test('apple touch icon is 180x180 and maskable icon is 512x512', () => {
  const appleTouchIcon = publicFile('icons/apple-touch-icon.png', 'apple-touch-icon');
  assert.deepEqual(pngDimensions(appleTouchIcon, 'apple-touch-icon'), { width: 180, height: 180 });

  const maskable = manifest.icons.find((icon) =>
    String(icon.purpose ?? '')
      .toLowerCase()
      .split(/\s+/)
      .includes('maskable'),
  );
  assert.ok(maskable, 'maskable icon is required');
  const maskablePath = publicFile(maskable.src, 'maskable icon');
  assert.deepEqual(pngDimensions(maskablePath, 'maskable icon'), { width: 512, height: 512 });
});
