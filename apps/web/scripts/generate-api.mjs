#!/usr/bin/env node
// Generate TypeScript API contracts from the committed FastAPI OpenAPI snapshot,
// or verify they are current. `--check` also verifies the snapshot against the
// live FastAPI app via scripts/export_openapi.py; `--check-types` verifies only
// the generated TypeScript (used in the Node-only frontend CI job).
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { generateApi } from 'swagger-typescript-api';

const scriptDir = dirname(fileURLToPath(import.meta.url));
const webDir = resolve(scriptDir, '..');
const repoRoot = resolve(webDir, '..', '..');
const defaultSchemaPath = resolve(webDir, 'openapi.json');
const defaultOutputPath = resolve(webDir, 'src', 'generated', 'api.ts');
const exportScript = resolve(repoRoot, 'scripts', 'export_openapi.py');

let mode = 'write';
let modeCount = 0;
let schemaPath = defaultSchemaPath;
let outputPath = defaultOutputPath;

const args = process.argv.slice(2);
for (let index = 0; index < args.length; index += 1) {
  const arg = args[index];
  if (arg === '--write' || arg === '--check' || arg === '--check-types') {
    mode = arg === '--check' ? 'check' : arg === '--check-types' ? 'check-types' : 'write';
    modeCount += 1;
  } else if (arg === '--schema' || arg === '--output') {
    const value = args[index + 1];
    if (!value) {
      console.error(`Missing value for ${arg}`);
      process.exit(2);
    }
    index += 1;
    if (arg === '--schema') schemaPath = resolve(value);
    else outputPath = resolve(value);
  } else {
    console.error(`Unknown option: ${arg}`);
    console.error(
      'Usage: node scripts/generate-api.mjs [--write|--check|--check-types] [--schema <path>] [--output <path>]',
    );
    process.exit(2);
  }
}
if (modeCount > 1) {
  console.error('Choose only one of --write, --check or --check-types');
  process.exit(2);
}

const HEADER = `/**
 * AUTO-GENERATED FILE - DO NOT EDIT.
 * Source: apps/web/openapi.json, exported from FastAPI app.openapi().
 * Generator: swagger-typescript-api (data contracts only).
 * Regenerate with: npm --prefix apps/web run generate:api
 */

`;

function pythonCommand() {
  if (process.env.WT_PYTHON) return process.env.WT_PYTHON;
  const candidates = process.platform === 'win32'
    ? [resolve(repoRoot, '.venv', 'Scripts', 'python.exe'), resolve(repoRoot, '.venv', 'Scripts', 'python')]
    : [resolve(repoRoot, '.venv', 'bin', 'python')];
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function runSchemaExport(check) {
  const commandArgs = [exportScript];
  if (check) commandArgs.push('--check');
  if (schemaPath !== defaultSchemaPath) commandArgs.push('--output', schemaPath);
  const result = spawnSync(pythonCommand(), commandArgs, { cwd: repoRoot, stdio: 'inherit' });
  if (result.error) {
    console.error(`Failed to run Python schema exporter: ${result.error.message}`);
    console.error('Set WT_PYTHON to a Python with project dependencies installed.');
    return false;
  }
  return result.status === 0;
}

async function renderTypes(currentSchemaPath = schemaPath) {
  if (!existsSync(currentSchemaPath)) {
    throw new Error(`Missing ${relative(repoRoot, currentSchemaPath)}; run npm run generate:api first`);
  }
  const result = await generateApi({
    input: currentSchemaPath,
    output: false,
    fileName: 'api.ts',
    generateClient: false,
    generateRouteTypes: false,
    enumStyle: 'union',
    sortTypes: true,
    silent: true,
  });
  const file = result.files.find((item) => item.fileExtension === '.ts');
  if (!file) throw new Error('swagger-typescript-api did not produce a TypeScript file');
  const body = file.fileContent.replace(/\r\n/g, '\n').trimEnd();
  return `${HEADER}${body}\n`;
}

async function main() {
  let schemaOk = true;
  if (mode !== 'check-types') {
    schemaOk = runSchemaExport(mode === 'check');
    if (mode === 'write' && !schemaOk) process.exit(1);
  }

  if (mode === 'write') {
    const content = await renderTypes();
    mkdirSync(dirname(outputPath), { recursive: true });
    writeFileSync(outputPath, content, 'utf8');
    console.log(`Wrote generated API types: ${relative(repoRoot, outputPath)}`);
    return;
  }

  const expected = await renderTypes();
  const actual = existsSync(outputPath) ? readFileSync(outputPath, 'utf8') : null;
  const typesOk = actual === expected;
  if (!typesOk) {
    console.error(`Generated API types are stale: ${relative(repoRoot, outputPath)}`);
    console.error('Run: npm --prefix apps/web run generate:api');
  } else {
    console.log(`Generated API types are up to date: ${relative(repoRoot, outputPath)}`);
  }
  if (!schemaOk || !typesOk) process.exitCode = 1;
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
