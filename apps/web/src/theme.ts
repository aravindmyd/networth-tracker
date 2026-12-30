export type ThemeMode = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'wt_theme_mode_v1';
export const THEME_COLOR_LIGHT = '#FFFFFF';
export const THEME_COLOR_DARK = '#0B0E14';
export const THEME_MODES: readonly ThemeMode[] = ['system', 'light', 'dark'];

export function parseThemeMode(value: unknown): ThemeMode {
  if (value === 'light' || value === 'dark' || value === 'system') return value;
  return 'system';
}

export function readThemeMode(
  storage?: Pick<Storage, 'getItem'> | null,
): ThemeMode {
  const target =
    storage !== undefined
      ? storage
      : typeof window !== 'undefined'
        ? window.localStorage
        : null;
  if (!target) return 'system';
  try {
    return parseThemeMode(target.getItem(THEME_STORAGE_KEY));
  } catch {
    return 'system';
  }
}

export function writeThemeMode(
  mode: ThemeMode,
  storage?: Pick<Storage, 'setItem'> | null,
): void {
  const target =
    storage !== undefined
      ? storage
      : typeof window !== 'undefined'
        ? window.localStorage
        : null;
  if (!target) return;
  try {
    target.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // Ignore storage quota / privacy mode failures.
  }
}

export function resolveTheme(mode: ThemeMode, prefersDark: boolean): ResolvedTheme {
  if (mode === 'dark') return 'dark';
  if (mode === 'light') return 'light';
  return prefersDark ? 'dark' : 'light';
}

export function systemPrefersDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

export function themeColorFor(resolved: ResolvedTheme): string {
  return resolved === 'dark' ? THEME_COLOR_DARK : THEME_COLOR_LIGHT;
}

export interface ApplyThemeOptions {
  root?: HTMLElement | null;
  meta?: HTMLMetaElement | null;
  prefersDark?: boolean;
}

export function applyTheme(
  mode: ThemeMode,
  options: ApplyThemeOptions = {},
): ResolvedTheme {
  const prefersDark = options.prefersDark ?? systemPrefersDark();
  const resolved = resolveTheme(mode, prefersDark);
  const root =
    options.root !== undefined
      ? options.root
      : typeof document !== 'undefined'
        ? document.documentElement
        : null;
  const meta =
    options.meta !== undefined
      ? options.meta
      : typeof document !== 'undefined'
        ? document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
        : null;

  if (root) {
    root.setAttribute('data-theme', resolved);
    root.style.colorScheme = resolved;
  }
  if (meta) {
    meta.setAttribute('content', themeColorFor(resolved));
  }
  return resolved;
}

let currentMode: ThemeMode | null = null;
let currentResolved: ResolvedTheme | null = null;
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) listener();
}

export function getThemeMode(): ThemeMode {
  if (currentMode === null) {
    currentMode = readThemeMode();
  }
  return currentMode;
}

export function getResolvedTheme(): ResolvedTheme {
  if (currentResolved === null) {
    currentResolved = resolveTheme(getThemeMode(), systemPrefersDark());
  }
  return currentResolved;
}

export function setThemeMode(mode: ThemeMode): ResolvedTheme {
  currentMode = parseThemeMode(mode);
  writeThemeMode(currentMode);
  currentResolved = applyTheme(currentMode);
  notify();
  return currentResolved;
}

export function toggleTheme(): ResolvedTheme {
  const next: ThemeMode = getResolvedTheme() === 'dark' ? 'light' : 'dark';
  return setThemeMode(next);
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * Initialize theme synchronously before React renders and track OS preference
 * changes while mode is set to `'system'`.
 */
export function initTheme(): () => void {
  currentMode = readThemeMode();
  currentResolved = applyTheme(currentMode);

  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return () => {};
  }
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  const onChange = () => {
    if (getThemeMode() !== 'system') return;
    currentResolved = applyTheme('system', { prefersDark: media.matches });
    notify();
  };
  media.addEventListener('change', onChange);
  return () => media.removeEventListener('change', onChange);
}
