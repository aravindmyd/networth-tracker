#!/usr/bin/env node
// Stamp dist/sw.js with a deterministic build hash so every changed build produces a new
// service worker (update detection) and a new versioned cache namespace.
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const PLACEHOLDER = '__WT_BUILD_VERSION__';
const scriptDir = dirname(fileURLToPath(import.meta.url));
const outDir = resolve(scriptDir, '..', 'dist');
const swPath = join(outDir, 'sw.js');

function listFiles(directory) {
  const files = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const full = join(directory, entry.name);
    if (entry.isDirectory()) files.push(...listFiles(full));
    else if (entry.isFile()) files.push(full);
  }
  return files;
}

if (!existsSync(swPath)) {
  throw new Error(`Built service worker not found at ${swPath}`);
}
const swTemplate = readFileSync(swPath, 'utf8');
if (!swTemplate.includes(PLACEHOLDER)) {
  throw new Error(`Built sw.js is missing the ${PLACEHOLDER} placeholder`);
}

const files = listFiles(outDir)
  .filter((file) => file !== swPath)
  .sort((a, b) => relative(outDir, a).localeCompare(relative(outDir, b)));
const hash = createHash('sha256');
hash.update(swTemplate);
for (const file of files) {
  hash.update(relative(outDir, file).split(sep).join('/'));
  hash.update(readFileSync(file));
}
const version = hash.digest('hex').slice(0, 16);
const stamped = swTemplate.split(PLACEHOLDER).join(version);
if (stamped.includes(PLACEHOLDER)) {
  throw new Error('Failed to replace every service worker build-version placeholder');
}
writeFileSync(swPath, stamped);
console.log(`Stamped service worker cache version ${version}`);
