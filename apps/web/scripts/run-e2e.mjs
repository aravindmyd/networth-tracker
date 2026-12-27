#!/usr/bin/env node
// Run the Playwright browser E2E suite against the built single-port FastAPI app.
// Builds the SPA (unless WT_E2E_SKIP_BUILD=1), starts uvicorn on a unique loopback port with a
// throwaway SQLite database/uploads dir in an isolated temp working directory, waits for /health,
// runs Playwright, and always terminates child process trees and cleans up the temp directory.
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import net from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const webDir = path.resolve(scriptDir, '..');
const repoRoot = path.resolve(webDir, '..', '..');
const activeChildren = new Set();

function log(message) {
  console.log(`[e2e] ${message}`);
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function environmentWithoutWT() {
  const result = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (!key.startsWith('WT_')) result[key] = value;
  }
  return result;
}

function sqliteUrl(filePath) {
  const normalized = filePath.replace(/\\/g, '/');
  if (normalized.startsWith('/')) {
    return `sqlite+aiosqlite:////${normalized.slice(1)}`;
  }
  return `sqlite+aiosqlite:///${normalized}`;
}

function findPython() {
  const configured = process.env.WT_E2E_PYTHON?.trim();
  if (configured) {
    const hasPathSeparator =
      path.isAbsolute(configured) ||
      configured.includes('/') ||
      configured.includes('\\');
    if (hasPathSeparator && !existsSync(configured)) {
      throw new Error(`WT_E2E_PYTHON does not exist: ${configured}`);
    }
    return configured;
  }
  const venvPython = process.platform === 'win32'
    ? path.join(repoRoot, '.venv', 'Scripts', 'python.exe')
    : path.join(repoRoot, '.venv', 'bin', 'python');
  if (existsSync(venvPython)) return venvPython;
  throw new Error(
    `Python interpreter not found at ${venvPython}. Run "uv sync --extra dev" or set WT_E2E_PYTHON.`,
  );
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      const port = typeof address === 'object' && address ? address.port : null;
      server.close((error) => {
        if (error) reject(error);
        else if (!port) reject(new Error('Could not allocate a local port'));
        else resolve(port);
      });
    });
  });
}

function isWindowsCommandShim(command) {
  return process.platform === 'win32' && /\.(cmd|bat)$/i.test(command);
}

function spawnTracked(command, args, options = {}) {
  const child = spawn(command, args, {
    cwd: options.cwd ?? repoRoot,
    env: options.env ?? process.env,
    stdio: options.stdio ?? 'inherit',
    detached: process.platform !== 'win32',
    shell: isWindowsCommandShim(command),
  });
  activeChildren.add(child);
  const remove = () => activeChildren.delete(child);
  child.once('close', remove);
  child.once('error', remove);
  return child;
}

function signalProcessTree(child, signal) {
  if (!child || typeof child.pid !== 'number') return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], {
      stdio: 'ignore',
      windowsHide: true,
    });
    return;
  }
  try {
    process.kill(-child.pid, signal);
  } catch {
    try {
      child.kill(signal);
    } catch {
      // Process already exited.
    }
  }
}

async function stopChild(child, graceMs = 4_000) {
  if (
    !child ||
    typeof child.pid !== 'number' ||
    child.exitCode !== null ||
    child.signalCode !== null
  ) {
    return;
  }
  const exited = new Promise((resolve) => child.once('close', resolve));
  signalProcessTree(child, 'SIGTERM');
  const stopped = await Promise.race([
    exited.then(() => true),
    delay(graceMs).then(() => false),
  ]);
  if (!stopped && child.exitCode === null && child.signalCode === null) {
    signalProcessTree(child, 'SIGKILL');
    await Promise.race([exited, delay(1_000)]);
  }
}

function runProcess(command, args, options = {}) {
  return new Promise((resolve, reject) => {
    const child = spawnTracked(command, args, options);
    let settled = false;
    child.once('error', (error) => {
      if (settled) return;
      settled = true;
      reject(error);
    });
    child.once('close', (code, signal) => {
      if (settled) return;
      settled = true;
      resolve({ code: code ?? 1, signal });
    });
  });
}

async function main() {
  const extraArgs = process.argv.slice(2);
  const python = findPython();
  const playwrightBin = path.join(
    webDir,
    'node_modules',
    '.bin',
    process.platform === 'win32' ? 'playwright.cmd' : 'playwright',
  );
  if (!existsSync(playwrightBin)) {
    throw new Error('Playwright is not installed. Run "npm ci" in apps/web first.');
  }

  const portOverride = process.env.WT_E2E_PORT?.trim();
  let configuredPort = null;
  if (portOverride) {
    if (!/^\d+$/.test(portOverride) || Number(portOverride) < 1 || Number(portOverride) > 65535) {
      throw new Error(`WT_E2E_PORT must be a TCP port between 1 and 65535 (got "${portOverride}")`);
    }
    configuredPort = Number(portOverride);
  }

  let tempDir = null;
  let serverLogs = '';
  let cleanedUp = false;

  async function cleanup() {
    if (cleanedUp) return;
    cleanedUp = true;
    await Promise.all([...activeChildren].map((child) => stopChild(child)));
    if (tempDir) {
      await rm(tempDir, { recursive: true, force: true });
    }
  }

  let signalHandled = false;
  const onSignal = async (signal) => {
    if (signalHandled) return;
    signalHandled = true;
    await cleanup();
    process.exit(signal === 'SIGINT' ? 130 : 143);
  };
  process.once('SIGINT', () => void onSignal('SIGINT'));
  process.once('SIGTERM', () => void onSignal('SIGTERM'));

  try {
    if (process.env.WT_E2E_SKIP_BUILD !== '1') {
      log('building SPA (set WT_E2E_SKIP_BUILD=1 to reuse apps/web/dist)...');
      const build = await runProcess(
        process.platform === 'win32' ? 'npm.cmd' : 'npm',
        ['run', 'build'],
        { cwd: webDir, env: environmentWithoutWT() },
      );
      if (build.code !== 0) {
        throw new Error(`SPA build failed with exit code ${build.code}`);
      }
    }
    if (!existsSync(path.join(webDir, 'dist', 'index.html'))) {
      throw new Error('apps/web/dist/index.html is missing; run "npm run build" first.');
    }

    const port = configuredPort ?? (await getFreePort());
    const baseURL = `http://127.0.0.1:${port}`;
    tempDir = await mkdtemp(path.join(tmpdir(), 'wealthtracker-e2e-'));
    const dbPath = path.join(tempDir, 'e2e.db');
    const uploadsDir = path.join(tempDir, 'uploads');
    await mkdir(uploadsDir, { recursive: true });
    const mcpToken = process.env.WT_E2E_MCP_TOKEN || randomBytes(32).toString('hex');

    const serverEnv = environmentWithoutWT();
    const srcDir = path.join(repoRoot, 'src');
    Object.assign(serverEnv, {
      PYTHONPATH: [srcDir, serverEnv.PYTHONPATH].filter(Boolean).join(path.delimiter),
      WT_ENVIRONMENT: 'development',
      WT_DATABASE_URL: sqliteUrl(dbPath),
      WT_AUTO_CREATE_TABLES: 'true',
      WT_STATIC_DIR: path.join(webDir, 'dist'),
      WT_UPLOADS_DIR: uploadsDir,
      WT_METAL_SCHEDULER_ENABLED: 'false',
      WT_METAL_PROVIDER: 'goodreturns',
      WT_EMAIL_API_KEY: '',
      WT_EMAIL_FROM: 'wealth@example.com',
      WT_EMAIL_API_URL: 'http://127.0.0.1:9/disabled',
      WT_MCP_AUTH_TOKEN: mcpToken,
      WT_SECRET_KEY: randomBytes(32).toString('hex'),
      WT_SESSION_COOKIE_SECURE: 'false',
      WT_FORCE_HTTPS: 'false',
      // Disable only the general API bucket so long E2E suites do not hit 429; login limits stay on.
      WT_API_RATE_LIMIT_MAX_REQUESTS: '0',
      WT_AUTH_MAX_LOGIN_ATTEMPTS: '20',
      PYTHONUNBUFFERED: '1',
    });

    log(`starting FastAPI + built SPA on ${baseURL} (temp SQLite: ${dbPath})...`);
    let serverError = null;
    const server = spawnTracked(
      python,
      [
        '-m',
        'uvicorn',
        'wealthtracker.main:app',
        '--host',
        '127.0.0.1',
        '--port',
        String(port),
      ],
      {
        // Run from the temp directory so a developer `.env` in the repo root is never loaded;
        // PYTHONPATH points at the checkout's src package.
        cwd: tempDir,
        env: serverEnv,
        stdio: ['ignore', 'pipe', 'pipe'],
      },
    );
    const appendLogs = (chunk) => {
      serverLogs = `${serverLogs}${chunk.toString()}`.slice(-24_000);
    };
    server.stdout?.on('data', appendLogs);
    server.stderr?.on('data', appendLogs);
    server.once('error', (error) => {
      serverError = error;
    });

    const processEnded = () =>
      server.exitCode !== null || server.signalCode !== null;

    const deadline = Date.now() + 30_000;
    let healthy = false;
    while (Date.now() < deadline) {
      if (serverError) {
        throw new Error(`Failed to start FastAPI server: ${serverError.message}\n${serverLogs}`);
      }
      if (processEnded()) {
        throw new Error(
          `FastAPI server exited early (code=${server.exitCode}, signal=${server.signalCode})\n${serverLogs}`,
        );
      }
      try {
        const response = await fetch(`${baseURL}/health`, {
          signal: AbortSignal.timeout(1_000),
        });
        if (response.ok) {
          healthy = true;
          break;
        }
      } catch {
        // Server is still starting; poll again.
      }
      await delay(200);
    }
    if (serverError) {
      throw new Error(`Failed to start FastAPI server: ${serverError.message}\n${serverLogs}`);
    }
    if (!healthy) {
      throw new Error(`Timed out waiting for ${baseURL}/health\n${serverLogs}`);
    }
    log('server ready');

    const testEnv = environmentWithoutWT();
    testEnv.WT_E2E_BASE_URL = baseURL;
    testEnv.WT_E2E_MCP_TOKEN = mcpToken;
    if (process.env.WT_E2E_CHROMIUM_EXECUTABLE_PATH) {
      testEnv.WT_E2E_CHROMIUM_EXECUTABLE_PATH =
        process.env.WT_E2E_CHROMIUM_EXECUTABLE_PATH;
    }
    const result = await runProcess(playwrightBin, ['test', ...extraArgs], {
      cwd: webDir,
      env: testEnv,
      stdio: 'inherit',
    });
    if (result.code !== 0 && serverLogs.trim()) {
      console.error('[e2e] FastAPI server logs:\n' + serverLogs);
    }
    process.exitCode = result.code;
  } catch (error) {
    if (serverLogs.trim()) {
      console.error('[e2e] FastAPI server logs:\n' + serverLogs);
    }
    throw error;
  } finally {
    await cleanup();
  }
}

main().catch((error) => {
  console.error(`[e2e] ${error instanceof Error ? error.message : String(error)}`);
  process.exitCode = 1;
});
