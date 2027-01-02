import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentType,
  type FormEvent,
} from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  type CustomView,
  type ExpenseBucket,
  type ExpenseCategory,
  type Household,
  type Income,
  type IncomeEntry,
  type MetalRateKey,
  type MetalRates,
  type MetalOverrideInput,
  type Owner,
  type Session,
} from '../api';
import { useAuth } from '../auth';
import { ConfirmPanel } from '../components/ConfirmPanel';
import { IncomeEntriesPanel } from '../components/IncomeEntriesPanel';
import { PASSWORD_POLICY_HINT, PasswordInput } from '../components/PasswordInput';
import { TwoFactorSection } from '../components/TwoFactorSection';
import { AgentAccessSection } from '../components/AgentAccess';
import { ImportExportSection } from '../components/ImportExport';
import { ScheduledCloudBackupCard } from '../components/ScheduledCloudBackupCard';
import { EmailIngestCard } from '../components/EmailIngestCard';
import { AppUpdatesCard } from '../components/AppUpdatesCard';
import { InstallAppCard } from '../components/InstallAppCard';
import { MembersAccessSection } from '../components/MembersAccess';
import {
  IconChevronDown,
  IconCoins,
  IconDownload,
  IconHistory,
  IconHome,
  IconInfo,
  IconKey,
  IconList,
  IconLock,
  IconMonitor,
  IconMoon,
  IconSearch,
  IconSettings,
  IconSun,
  IconUsers,
  IconWallet,
} from '../components/icons';
import {
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import { BUCKET_LABELS, EXPENSE_BUCKET_OPTIONS } from '../expenses';
import { isBudgetTrackedBucket } from '../expenseBudgets';
import {
  currentMonthKolkata,
  formatDate,
  formatDateTime,
  formatInr,
  formatMonth,
  formatRateValue,
  paiseToRupeesInput,
  rupeesToPaise,
} from '../format';
import { removeActionLabel, removeTitle } from '../copy';
import { isOwnerRole } from '../invite';
import {
  canInstall,
  isIOS,
  isInstallDismissed,
  isStandalone,
  subscribeInstallPrompt,
} from '../installPrompt';
import { roleLabel } from '../labels';
import {
  DEFAULT_SETTINGS_SECTION_ID,
  filterSettingsSections,
  resolveSettingsSectionId,
  SETTINGS_GROUPS,
  SETTINGS_SECTIONS,
  settingsSectionById,
  type SettingsSectionId,
} from '../settingsSections';
import {
  getThemeMode,
  setThemeMode,
  subscribeTheme,
  type ThemeMode,
} from '../theme';
import { useApi } from '../useApi';
import './Settings.css';

const METAL_FIELDS: { key: MetalRateKey; label: string }[] = [
  { key: 'gold24k_per_gram', label: 'Gold 24k' },
  { key: 'gold22k_per_gram', label: 'Gold 22k' },
  { key: 'gold18k_per_gram', label: 'Gold 18k' },
  { key: 'silver999_per_gram', label: 'Silver 999' },
  { key: 'platinum999_per_gram', label: 'Platinum 999' },
];

type MetalValues = Record<MetalRateKey, string>;

type SettingsIcon = ComponentType<{ size?: number; className?: string }>;

const SECTION_ICONS: Record<SettingsSectionId, SettingsIcon> = {
  household: IconHome,
  owners: IconUsers,
  views: IconList,
  income: IconWallet,
  'expense-categories': IconList,
  'metal-rates': IconCoins,
  'import-export': IconDownload,
  members: IconSettings,
  sessions: IconHistory,
  'change-password': IconLock,
  agent: IconKey,
  appearance: IconSun,
  'pwa-install': IconDownload,
  'app-updates': IconInfo,
};

function metalToValues(rate: MetalRates | null): MetalValues {
  const value = (input: number | null | undefined) =>
    input === null || input === undefined ? '' : String(input);
  return {
    gold24k_per_gram: value(rate?.gold24k_per_gram),
    gold22k_per_gram: value(rate?.gold22k_per_gram),
    gold18k_per_gram: value(rate?.gold18k_per_gram),
    silver999_per_gram: value(rate?.silver999_per_gram),
    platinum999_per_gram: value(rate?.platinum999_per_gram),
  };
}

function HouseholdSection({ isOwner }: { isOwner: boolean }) {
  const { user } = useAuth();
  return (
    <section className="section" id="household">
      <h2 className="serif" tabIndex={-1}>
        Household details
      </h2>
      <p className="section-intro muted">
        Account role, household ID, and whether unpaid card statement bills count as liabilities.
      </p>
      <dl className="kv settings-kv">
        <div className="kv-row">
          <dt className="muted">Name</dt>
          <dd>{user?.name ?? '—'}</dd>
        </div>
        <div className="kv-row">
          <dt className="muted">Email</dt>
          <dd>{user?.email ?? '—'}</dd>
        </div>
        <div className="kv-row">
          <dt className="muted">Access role</dt>
          <dd>{roleLabel(user?.role)}</dd>
        </div>
        <div className="kv-row">
          <dt className="muted">Household ID</dt>
          <dd className="fig">{user?.household_id ?? '—'}</dd>
        </div>
      </dl>
      <CardBillsLiabilitySetting isOwner={isOwner} />
    </section>
  );
}

function CardBillsLiabilitySetting({ isOwner }: { isOwner: boolean }) {
  const { data, loading, error, reload } = useApi<Household>(() => api.getHousehold(), []);
  const [value, setValue] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const checked = value ?? data?.include_card_bills_in_liabilities ?? false;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !isOwner) return;
    setBusy(true);
    setFormError(null);
    setNotice(null);
    try {
      const updated = await api.updateHousehold({ include_card_bills_in_liabilities: checked });
      setValue(updated.include_card_bills_in_liabilities);
      setNotice(
        updated.include_card_bills_in_liabilities
          ? 'Unpaid card bills are included in Total liabilities.'
          : 'Unpaid card bills are no longer included in Total liabilities.',
      );
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Loading label="Loading household settings…" />;
  if (error) return <ErrorBlock message={error} onRetry={reload} />;
  return (
    <form className="form settings-form" onSubmit={handleSubmit} noValidate>
      <label className="owner-check">
        <input
          type="checkbox"
          checked={checked}
          disabled={!isOwner || busy}
          onChange={(event) => setValue(event.target.checked)}
        />
        <span>Include unpaid credit card bills in Total liabilities</span>
      </label>
      <p className="hint form-hint">
        Adds unpaid statement remainders to Total liabilities and net worth. Off by default.
      </p>
      {!isOwner && <p className="hint">Only household admins can change this setting.</p>}
      {formError && <ErrorNote message={formError} />}
      {notice && <Notice>{notice}</Notice>}
      {isOwner && (
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Saving…' : 'Save liabilities setting'}
          </button>
        </div>
      )}
    </form>
  );
}

function ImportExportNotice() {
  return (
    <section className="section" id="import-export">
      <h2 className="serif" tabIndex={-1}>
        Import &amp; export
      </h2>
      <p className="section-intro muted">
        Only household admins can export backups or import data. CSV import templates remain
        available from the API for authenticated users.
      </p>
    </section>
  );
}

function useIsMobileSettings(): boolean {
  const [isMobile, setIsMobile] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(max-width: 1023px)').matches,
  );

  useEffect(() => {
    const query = window.matchMedia('(max-width: 1023px)');
    const update = () => setIsMobile(query.matches);
    update();
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);

  return isMobile;
}

function SettingsProfile() {
  const { user } = useAuth();
  const initial = (user?.name?.trim().charAt(0) || user?.email?.charAt(0) || 'A').toUpperCase();
  return (
    <div className="settings-profile-block">
      <section className="settings-profile" aria-label="Signed in account">
        <span className="settings-profile-avatar" aria-hidden="true">
          {initial}
        </span>
        <div className="settings-profile-body">
          <h2 className="settings-profile-name">{user?.name || user?.email || 'Account'}</h2>
          <p className="settings-profile-email">{user?.email}</p>
        </div>
      </section>
      <dl className="settings-profile-details" aria-label="Account details">
        <div>
          <dt>Access role</dt>
          <dd>{roleLabel(user?.role)}</dd>
        </div>
        <div>
          <dt>Household ID</dt>
          <dd className="fig">{user?.household_id || 'Unavailable'}</dd>
        </div>
        <div>
          <dt>Version</dt>
          <dd className="fig">v{__APP_VERSION__}</dd>
        </div>
      </dl>
    </div>
  );
}

const THEME_OPTIONS: { value: ThemeMode; label: string; Icon: SettingsIcon }[] = [
  { value: 'system', label: 'System', Icon: IconMonitor },
  { value: 'light', label: 'Light', Icon: IconSun },
  { value: 'dark', label: 'Dark', Icon: IconMoon },
];

function AppearanceSection({ asPanel = false }: { asPanel?: boolean }) {
  const mode = useSyncExternalStore(subscribeTheme, getThemeMode, () => 'system');
  return (
    <section
      id="appearance"
      className={asPanel ? 'section settings-appearance' : 'settings-appearance'}
      aria-labelledby="appearance-heading"
    >
      <div className="settings-appearance-copy">
        <h2
          id="appearance-heading"
          className={asPanel ? 'serif settings-appearance-title' : 'settings-appearance-title'}
          tabIndex={asPanel ? -1 : undefined}
        >
          Appearance
        </h2>
        <p className="settings-appearance-desc muted">
          Choose your theme preference. Resolves before first paint to prevent flashing.
        </p>
      </div>
      <div className="theme-segmented" role="radiogroup" aria-labelledby="appearance-heading">
        {THEME_OPTIONS.map(({ value, label, Icon }) => {
          const selected = mode === value;
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={selected}
              className={`theme-option${selected ? ' is-active' : ''}`}
              onClick={() => setThemeMode(value)}
            >
              <Icon size={15} aria-hidden="true" />
              <span>{label}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const isMobile = useIsMobileSettings();
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const nativeInstallable = useSyncExternalStore(
    subscribeInstallPrompt,
    canInstall,
    () => false,
  );
  const [installDismissed, setInstallDismissed] = useState(() => isInstallDismissed());
  const installAvailable =
    !installDismissed && !isStandalone() && (nativeInstallable || isIOS());
  const isOwner = isOwnerRole(user?.role);
  const hashId = location.hash.startsWith('#') ? location.hash.slice(1) : '';
  const hashSection = settingsSectionById(hashId);
  const hasValidHash = hashSection !== undefined;
  const activeId = resolveSettingsSectionId(location.hash);
  const [mobileOpenId, setMobileOpenId] = useState<SettingsSectionId | null>(
    () => hashSection?.id ?? DEFAULT_SETTINGS_SECTION_ID,
  );
  const focusTargetId = isMobile ? mobileOpenId : activeId;
  const panelRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<SettingsSectionId | null | undefined>(undefined);
  const ignoreHashSyncRef = useRef(false);

  useEffect(() => {
    if (ignoreHashSyncRef.current) {
      ignoreHashSyncRef.current = false;
      return;
    }
    if (hashSection) {
      setMobileOpenId(hashSection.id);
    } else if (location.hash === '') {
      setMobileOpenId(DEFAULT_SETTINGS_SECTION_ID);
    }
  }, [hashSection, location.hash]);

  useEffect(() => {
    const previous = previousFocusRef.current;
    const isInitial = previous === undefined;
    if (isInitial && !hasValidHash) {
      previousFocusRef.current = focusTargetId;
      return;
    }
    if (previous === focusTargetId) return;
    previousFocusRef.current = focusTargetId;
    if (!focusTargetId) return;
    window.requestAnimationFrame(() => {
      if (isMobile) {
        const section = document.getElementById(focusTargetId);
        section?.scrollIntoView({ block: 'start' });
        section?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
        return;
      }
      window.scrollTo(0, 0);
      panelRef.current?.querySelector<HTMLElement>('h2')?.focus({ preventScroll: true });
    });
  }, [focusTargetId, hasValidHash, isMobile]);

  function toggleMobileSection(id: SettingsSectionId) {
    if (mobileOpenId === id) {
      setMobileOpenId(null);
      if (location.hash) {
        ignoreHashSyncRef.current = true;
        navigate('/settings');
      }
      return;
    }
    setMobileOpenId(id);
    navigate(`/settings#${id}`);
  }

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError(null);
    try {
      await logout();
      navigate('/login', { replace: true });
    } catch (err) {
      setLogoutError(errorMessage(err));
      setLoggingOut(false);
    }
  }

  function renderPanel(id: SettingsSectionId) {
    if (id === 'household') return <HouseholdSection isOwner={isOwner} />;
    if (id === 'members') return <MembersAccessSection isOwner={isOwner} />;
    if (id === 'owners') return <OwnersSection isOwner={isOwner} />;
    if (id === 'views') return <CustomViewsSection isOwner={isOwner} />;
    if (id === 'income') return <IncomeSection />;
    if (id === 'expense-categories') return <ExpenseCategoriesSection />;
    if (id === 'metal-rates') return <MetalRatesSection isOwner={isOwner} />;
    if (id === 'import-export') {
      return (
        <>
          {isOwner ? <ImportExportSection /> : <ImportExportNotice />}
          <ScheduledCloudBackupCard canRun={isOwner} />
          <EmailIngestCard canSync={isOwner} />
        </>
      );
    }
    if (id === 'sessions') {
      return (
        <SessionsSection
          onSignOut={handleLogout}
          loggingOut={loggingOut}
          logoutError={logoutError}
        />
      );
    }
    if (id === 'change-password') return <ChangePasswordSection />;
    if (id === 'agent') return <AgentAccessSection isOwner={isOwner} />;
    if (id === 'appearance') return <AppearanceSection asPanel />;
    if (id === 'pwa-install' && installAvailable) {
      return (
        <InstallAppCard id="pwa-install" onDismiss={() => setInstallDismissed(true)} />
      );
    }
    if (id === 'app-updates') return <AppUpdatesCard />;
    return null;
  }

  const visibleSections = installAvailable
    ? SETTINGS_SECTIONS
    : SETTINGS_SECTIONS.filter((section) => section.id !== 'pwa-install');
  const filteredSections = filterSettingsSections(searchQuery).filter((section) =>
    visibleSections.some((visible) => visible.id === section.id),
  );
  const trimmedQuery = searchQuery.trim();

  return (
    <div className="page settings-page">
      <PageHead
        title="Settings"
        sub="Manage household data, appearance, budgets, and app updates"
      />
      <SettingsProfile />

      {isMobile ? (
        <div className="settings-mobile">
          <div className="settings-search">
            <label className="settings-search-label" htmlFor="settings-search">
              Search settings
            </label>
            <div className="settings-search-field">
              <IconSearch size={17} aria-hidden="true" />
              <input
                id="settings-search"
                className="input settings-search-input"
                type="search"
                placeholder="Search settings"
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
              />
            </div>
          </div>

          {filteredSections.length === 0 ? (
            <p className="settings-search-empty" role="status">
              No settings match &quot;{trimmedQuery}&quot;.
            </p>
          ) : (
            SETTINGS_GROUPS.map((group) => {
              const sections = filteredSections.filter((section) => section.group === group.id);
              if (sections.length === 0) return null;
              return (
                <section
                  key={group.id}
                  className="settings-accordion-group"
                  aria-labelledby={`settings-group-${group.id}`}
                >
                  <div className="settings-group-head">
                    <h2 id={`settings-group-${group.id}`} className="settings-group-title">
                      {group.label}
                    </h2>
                    <p className="settings-group-desc">{group.description}</p>
                  </div>
                  <div className="settings-accordion">
                    {sections.map((section) => {
                      const Icon = SECTION_ICONS[section.id];
                      const open = mobileOpenId === section.id;
                      return (
                        <div
                          key={section.id}
                          className={`settings-accordion-item${open ? ' is-open' : ''}`}
                        >
                          <h3 className="settings-accordion-heading">
                            <button
                              type="button"
                              className="settings-accordion-trigger"
                              id={`settings-trigger-${section.id}`}
                              aria-expanded={open}
                              aria-controls={`settings-accordion-panel-${section.id}`}
                              onClick={() => toggleMobileSection(section.id)}
                            >
                              <span className="settings-nav-icon" aria-hidden="true">
                                <Icon size={17} />
                              </span>
                              <span className="settings-accordion-label">{section.label}</span>
                              <IconChevronDown
                                size={18}
                                className="settings-accordion-chevron"
                                aria-hidden="true"
                              />
                            </button>
                          </h3>
                          <div
                            className="settings-accordion-panel"
                            id={`settings-accordion-panel-${section.id}`}
                            role="region"
                            aria-labelledby={`settings-trigger-${section.id}`}
                            hidden={!open}
                          >
                            {open && renderPanel(section.id)}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })
          )}
        </div>
      ) : (
        <div className="settings-layout">
          <aside className="settings-sidebar">
            <nav className="settings-nav" aria-label="Settings sections">
              {SETTINGS_GROUPS.map((group) => {
                const sections = visibleSections.filter(
                  (section) => section.group === group.id,
                );
                if (sections.length === 0) return null;
                return (
                  <div key={group.id} className="settings-nav-group">
                    <h2 id={`settings-nav-${group.id}`} className="settings-nav-title">
                      {group.label}
                    </h2>
                    <ul className="settings-nav-list" aria-labelledby={`settings-nav-${group.id}`}>
                      {sections.map((section) => {
                        const Icon = SECTION_ICONS[section.id];
                        const current = activeId === section.id;
                        return (
                          <li key={section.id}>
                            <Link
                              to={`/settings#${section.id}`}
                              className="settings-nav-link"
                              aria-current={current ? 'page' : undefined}
                            >
                              <span className="settings-nav-icon" aria-hidden="true">
                                <Icon size={17} />
                              </span>
                              <span className="settings-nav-label">{section.label}</span>
                            </Link>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                );
              })}
            </nav>
          </aside>
          <div className="settings-content">
            <div className="settings-panel" ref={panelRef}>
              {renderPanel(activeId)}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ChangePasswordSection() {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);
    if (!currentPassword) {
      setError('Enter your current password.');
      return;
    }
    if (newPassword.length < 8) {
      setError('Use at least 8 characters for the new password.');
      return;
    }
    if (newPassword.length > 20) {
      setError('Use at most 20 characters for the new password.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('The new password and confirmation do not match.');
      return;
    }
    if (newPassword === currentPassword) {
      setError('The new password must be different from the current password.');
      return;
    }
    setBusy(true);
    try {
      await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      window.dispatchEvent(new Event('wt:sessions-changed'));
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setNotice('Password changed. Other signed-in sessions have been signed out.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section" id="change-password">
      <h2 className="serif" tabIndex={-1}>Change password</h2>
      <p className="section-intro muted">
        Use 8–20 characters. Changing your password signs out all other sessions.
      </p>
      <form className="form settings-form" onSubmit={handleSubmit} noValidate>
        <Field label="Current password" htmlFor="current-password">
          <PasswordInput
            id="current-password"
            labelForToggle="current password"
            autoComplete="current-password"
            maxLength={128}
            value={currentPassword}
            onChange={(event) => setCurrentPassword(event.target.value)}
          />
        </Field>
        <Field
          label="New password"
          htmlFor="new-password"
          hint={PASSWORD_POLICY_HINT}
        >
          <PasswordInput
            id="new-password"
            labelForToggle="new password"
            autoComplete="new-password"
            maxLength={20}
            value={newPassword}
            onChange={(event) => setNewPassword(event.target.value)}
          />
        </Field>
        <Field label="Confirm new password" htmlFor="confirm-password">
          <PasswordInput
            id="confirm-password"
            labelForToggle="confirm new password"
            autoComplete="new-password"
            maxLength={20}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
          />
        </Field>
        {error && <ErrorNote message={error} />}
        {notice && <Notice>{notice}</Notice>}
        <div className="form-actions">
          <button type="submit" className="btn-quiet" disabled={busy}>
            {busy ? 'Changing…' : 'Change password'}
          </button>
        </div>
      </form>
      <TwoFactorSection />
    </section>
  );
}

function parseSessionTime(value: string): number {
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(value);
  const parsed = new Date(hasZone ? value : `${value.replace(' ', 'T')}Z`).getTime();
  return Number.isNaN(parsed) ? 0 : parsed;
}

function sessionStatus(session: Session): 'current' | 'active' | 'revoked' | 'expired' {
  if (session.current) return 'current';
  if (session.revoked_at) return 'revoked';
  if (parseSessionTime(session.expires_at) <= Date.now()) return 'expired';
  return 'active';
}

function describeAgent(userAgent: string | null): string {
  if (!userAgent) return 'Unknown device';
  const browser = /EdgiOS\/|EdgA\/|Edg\//.test(userAgent)
    ? 'Edge'
    : /CriOS\//.test(userAgent)
      ? 'Chrome'
      : /FxiOS\//.test(userAgent)
        ? 'Firefox'
        : /Chrome\//.test(userAgent)
          ? 'Chrome'
          : /Firefox\//.test(userAgent)
            ? 'Firefox'
            : /Safari\//.test(userAgent)
              ? 'Safari'
              : null;
  const os = /Android/i.test(userAgent)
    ? 'Android'
    : /iPhone|iPad|iPod/i.test(userAgent)
      ? 'iOS'
      : /Windows/i.test(userAgent)
        ? 'Windows'
        : /Mac OS X|Macintosh/i.test(userAgent)
          ? 'macOS'
          : /Linux/i.test(userAgent)
            ? 'Linux'
            : null;
  if (browser && os) return `${browser} on ${os}`;
  if (browser) return browser;
  if (os) return os;
  return 'Unknown device';
}

const SESSION_RANK = { current: 0, active: 1, revoked: 2, expired: 2 } as const;

function SessionsSection({
  onSignOut,
  loggingOut,
  logoutError,
}: {
  onSignOut: () => Promise<void>;
  loggingOut: boolean;
  logoutError: string | null;
}) {
  const { data, loading, error, reload } = useApi<Session[]>(() => api.listSessions(), []);
  const [revokingId, setRevokingId] = useState<number | null>(null);
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const onSessionsChanged = () => {
      setNotice(null);
      setActionError(null);
      setConfirmId(null);
      reload();
    };
    window.addEventListener('wt:sessions-changed', onSessionsChanged);
    return () => window.removeEventListener('wt:sessions-changed', onSessionsChanged);
  }, [reload]);

  const sessions = (data ?? [])
    .map((session) => ({ session, status: sessionStatus(session) }))
    .sort(
      (a, b) =>
        SESSION_RANK[a.status] - SESSION_RANK[b.status] || b.session.id - a.session.id,
    );
  const confirmSession = sessions.find(({ session }) => session.id === confirmId)?.session ?? null;

  function askRevoke(session: Session, trigger: HTMLButtonElement) {
    if (revokingId !== null || loading) return;
    triggerRef.current = trigger;
    setActionError(null);
    setNotice(null);
    setConfirmId(session.id);
  }

  function cancelRevoke() {
    if (revokingId !== null) return;
    setConfirmId(null);
    setActionError(null);
  }

  async function handleRevoke(session: Session) {
    if (revokingId !== null) return;
    setRevokingId(session.id);
    setActionError(null);
    setNotice(null);
    try {
      await api.revokeSession(session.id);
      setConfirmId(null);
      setNotice(
        `Session for ${describeAgent(session.user_agent)} revoked. That device will need to sign in again.`,
      );
      reload();
      window.requestAnimationFrame(() => headingRef.current?.focus());
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setRevokingId(null);
    }
  }

  return (
    <section className="section" id="sessions">
      <h2 className="serif" ref={headingRef} tabIndex={-1}>
        Sessions
      </h2>
      <p className="section-intro muted">
        Active devices signed in to your account. Revoke any session you do not recognise.
      </p>

      {notice && <Notice>{notice}</Notice>}

      {error && !loading && <ErrorBlock message={error} onRetry={reload} />}

      {loading && data === null ? (
        <Loading label="Loading sessions…" />
      ) : data === null ? null : sessions.length === 0 ? (
        <p className="muted">No sessions recorded.</p>
      ) : (
        <>
          <div className="ledger sessions-list">
            {sessions.map(({ session, status }) => {
              const inactive = status === 'revoked' || status === 'expired';
              return (
                <div
                  key={session.id}
                  className={`row session-row${inactive ? ' session-inactive' : ''}`}
                >
                  <div className="row-main">
                    <div className="session-title-row">
                      <span className="row-title">
                        {describeAgent(session.user_agent)}
                      </span>
                      {status === 'current' && (
                        <span className="tag session-tag-current">This device</span>
                      )}
                      {status === 'active' && <span className="tag">Active</span>}
                      {status === 'revoked' && <span className="tag">Revoked</span>}
                      {status === 'expired' && <span className="tag">Expired</span>}
                    </div>
                    <div className="row-meta">
                      Signed in {formatDateTime(session.created_at)} · Expires{' '}
                      {formatDateTime(session.expires_at)}
                      {session.revoked_at ? ` · Revoked ${formatDateTime(session.revoked_at)}` : ''}
                    </div>
                    <div className="row-meta">
                      <span>IP: {session.ip || 'Not recorded'}</span>
                      {session.user_agent && (
                        <>
                          {' '}· <span>{session.user_agent}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="session-action">
                    {status === 'active' && (
                      <button
                        type="button"
                        className="lnk-btn"
                        onClick={(event) => askRevoke(session, event.currentTarget)}
                        disabled={revokingId !== null || loading}
                        aria-label={`Revoke session for ${describeAgent(session.user_agent)}`}
                      >
                        Revoke
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {confirmSession && (
            <ConfirmPanel
              title={`Revoke session for ${describeAgent(confirmSession.user_agent)}?`}
              headingId="session-confirm-title"
              headingLevel={3}
              onCancel={cancelRevoke}
              busy={revokingId !== null}
              returnFocusRef={triggerRef}
            >
              <p className="panel-intro">
                That device will be signed out and will need to sign in again.
              </p>
              {actionError && <ErrorNote message={actionError} />}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => void handleRevoke(confirmSession)}
                  disabled={revokingId !== null}
                >
                  {revokingId === confirmSession.id ? 'Revoking…' : 'Revoke session'}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={cancelRevoke}
                  disabled={revokingId !== null}
                >
                  Cancel
                </button>
              </div>
            </ConfirmPanel>
          )}

          <p className="hint session-hint">
            This device&apos;s session is marked above and cannot be revoked from the list. Use
            sign out below to end it.
          </p>
        </>
      )}

      <div className="form-actions session-signout">
        <button
          type="button"
          className="btn-quiet"
          onClick={() => void onSignOut()}
          disabled={loggingOut}
        >
          {loggingOut ? 'Signing out…' : 'Sign out on this device'}
        </button>
      </div>
      {logoutError && <ErrorNote message={logoutError} />}
    </section>
  );
}

function OwnersSection({ isOwner }: { isOwner: boolean }) {
  const { data: owners, loading, error, reload } = useApi(() => api.listOwners(), []);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const activeCount = (owners ?? []).filter((owner) => owner.active).length;

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('Enter a name for the family member.');
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const created = await api.createOwner(trimmed);
      setName('');
      setNotice(`${created.name} added. You can now assign assets and loans to ${created.name}.`);
      reload();
      window.dispatchEvent(new Event('wt:owners-changed'));
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function toggle(owner: Owner) {
    if (rowBusy !== null) return;
    setNotice(null);
    setFormError(null);
    setRowBusy(owner.id);
    try {
      const updated = await api.updateOwner(owner.id, { active: !owner.active });
      setNotice(
        updated.active
          ? `${updated.name} reactivated.`
          : `${updated.name} deactivated. Their name stays on past records.`,
      );
      reload();
      window.dispatchEvent(new Event('wt:owners-changed'));
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  return (
    <section className="section" id="owners">
      <h2 className="serif" tabIndex={-1}>Family members</h2>
      <p className="section-intro muted">
        People (or “Joint”) you can assign assets, loans, insurance and income to (no login needed).
      </p>
      {loading ? (
        <Loading label="Loading family members…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <>
          <div className="ledger owners-list">
            {(owners ?? []).map((owner) => (
              <div
                key={owner.id}
                className="row"
                style={{ gridTemplateColumns: 'minmax(0,1fr) auto auto', alignItems: 'center' }}
              >
                <span>{owner.name}</span>
                <span className="tag">{owner.active ? 'Active' : 'Inactive'}</span>
                {isOwner && (
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => void toggle(owner)}
                    disabled={rowBusy === owner.id || (owner.active && activeCount <= 1)}
                    title={
                      owner.active && activeCount <= 1 ? 'At least one active family member is needed' : undefined
                    }
                  >
                    {rowBusy === owner.id ? 'Saving…' : owner.active ? 'Deactivate' : 'Reactivate'}
                  </button>
                )}
              </div>
            ))}
          </div>
          {isOwner ? (
            <form className="form settings-form" onSubmit={handleAdd} noValidate>
              <Field
                label="Family member name"
                htmlFor="owner-name"
                hint="For example a spouse, parent, or Joint for shared ownership."
              >
                <input
                  id="owner-name"
                  className="input"
                  type="text"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="e.g. Family member"
                  autoComplete="off"
                />
              </Field>
              {formError && <ErrorNote message={formError} />}
              {notice && <Notice>{notice}</Notice>}
              <div className="form-actions">
                <button type="submit" className="btn" disabled={busy}>
                  {busy ? 'Adding…' : 'Add family member'}
                </button>
              </div>
            </form>
          ) : (
            <p className="hint">Only household admins can add or change family member labels.</p>
          )}
        </>
      )}
    </section>
  );
}

function CustomViewsSection({ isOwner }: { isOwner: boolean }) {
  const { data, loading, error, reload } = useApi<{ owners: Owner[]; views: CustomView[] }>(
    async () => {
      const [owners, views] = await Promise.all([api.listOwners(), api.listViews()]);
      return { owners, views };
    },
    [],
  );
  const [name, setName] = useState('');
  const [members, setMembers] = useState<string[]>([]);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const removeViewTriggerRef = useRef<HTMLElement | null>(null);

  const owners = data?.owners ?? [];
  const views = data?.views ?? [];
  const selectableOwners = owners.filter((owner) => owner.active || members.includes(owner.name));
  const confirmView = views.find((view) => view.id === confirmId) ?? null;

  useEffect(() => {
    const onChange = () => reload();
    window.addEventListener('wt:owners-changed', onChange);
    return () => window.removeEventListener('wt:owners-changed', onChange);
  }, [reload]);

  function resetForm() {
    setName('');
    setMembers([]);
    setEditingId(null);
    setFormError(null);
  }

  function startEdit(view: CustomView) {
    setNotice(null);
    setRowError(null);
    setConfirmId(null);
    setEditingId(view.id);
    setName(view.name);
    setMembers([...view.members]);
    setFormError(null);
  }

  function toggleMember(memberName: string) {
    setMembers((previous) =>
      previous.includes(memberName)
        ? previous.filter((item) => item !== memberName)
        : [...previous, memberName],
    );
    setFormError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    setRowError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('Enter a name for the view.');
      return;
    }
    if (members.length === 0) {
      setFormError('Choose at least one family member for this view.');
      return;
    }
    // Keep owner order for a predictable member list.
    const orderedMembers = owners
      .map((owner) => owner.name)
      .filter((ownerName) => members.includes(ownerName));
    setBusy(true);
    setFormError(null);
    try {
      if (editingId !== null) {
        const updated = await api.updateView(editingId, {
          name: trimmed,
          members: orderedMembers,
        });
        setNotice(`View "${updated.name}" updated.`);
      } else {
        const created = await api.createView({ name: trimmed, members: orderedMembers });
        setNotice(`View "${created.name}" added. Pick it in the Viewing bar above.`);
      }
      resetForm();
      reload();
      window.dispatchEvent(new Event('wt:views-changed'));
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function removeView(view: CustomView) {
    if (rowBusy !== null) return;
    setRowBusy(view.id);
    setRowError(null);
    setNotice(null);
    try {
      await api.deleteView(view.id);
      setConfirmId(null);
      if (editingId === view.id) resetForm();
      setNotice(`View "${view.name}" removed.`);
      reload();
      window.dispatchEvent(new Event('wt:views-changed'));
    } catch (err) {
      setRowError(errorMessage(err));
    } finally {
      setRowBusy(null);
    }
  }

  return (
    <section className="section" id="views">
      <h2 className="serif" tabIndex={-1}>Custom views</h2>
      <p className="section-intro muted">
        Group family members into saved views for combined net worth, assets and loans.
      </p>
      {loading ? (
        <Loading label="Loading custom views…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <>
          {views.length === 0 ? (
            <p className="muted">No custom views yet.</p>
          ) : (
            <div className="ledger views-list">
              {views.map((view) => (
                <div
                  key={view.id}
                  className="row"
                  style={{ gridTemplateColumns: 'minmax(0,1fr) auto', alignItems: 'center' }}
                >
                  <div className="row-main">
                    <div className="row-title">{view.name}</div>
                    <div className="row-meta muted">{view.members.join(' + ')}</div>
                  </div>
                  {isOwner && (
                    <span style={{ display: 'flex', gap: 14, whiteSpace: 'nowrap' }}>
                      <button type="button" className="lnk-btn" onClick={() => startEdit(view)}>
                        Edit
                      </button>
                      <button
                        type="button"
                        className="lnk-btn"
                        onClick={(event) => {
                          removeViewTriggerRef.current = event.currentTarget;
                          setNotice(null);
                          setRowError(null);
                          setConfirmId(view.id);
                          setEditingId(null);
                        }}
                      >
                        Remove
                      </button>
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}

          {isOwner && confirmView && (
            <ConfirmPanel
              title={removeTitle(`view “${confirmView.name}”`)}
              headingLevel={3}
              className="panel confirm-panel"
              onCancel={() => {
                setConfirmId(null);
                setRowError(null);
              }}
              busy={rowBusy !== null}
              returnFocusRef={removeViewTriggerRef}
            >
              <p className="panel-intro">
                This removes the saved view only. Family members and their records are unchanged.
              </p>
              {rowError && <ErrorNote message={rowError} />}
              <div className="form-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => void removeView(confirmView)}
                  disabled={rowBusy !== null}
                >
                  {rowBusy !== null ? 'Removing…' : removeActionLabel('view')}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => {
                    setConfirmId(null);
                    setRowError(null);
                  }}
                  disabled={rowBusy !== null}
                >
                  Cancel
                </button>
              </div>
            </ConfirmPanel>
          )}

          {isOwner ? (
          <form className="form settings-form views-form" onSubmit={handleSubmit} noValidate>
            <h3 className="serif form-subhead">
              {editingId !== null ? 'Edit view' : 'Add view'}
            </h3>
            <Field
              label="View name"
              htmlFor="view-name"
              hint="For example Me + Spouse, Our family, Parents."
            >
              <input
                id="view-name"
                className="input"
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Me + Spouse"
                autoComplete="off"
              />
            </Field>
            <fieldset className="view-members">
              <legend className="field-label">Family members</legend>
              <div className="owner-checks">
                {selectableOwners.length === 0 ? (
                  <span className="muted">Add family members above first.</span>
                ) : (
                  selectableOwners.map((owner) => (
                    <label key={owner.id} className="owner-check">
                      <input
                        type="checkbox"
                        checked={members.includes(owner.name)}
                        onChange={() => toggleMember(owner.name)}
                      />
                      <span>{owner.name}</span>
                      {!owner.active && <span className="tag">Inactive</span>}
                    </label>
                  ))
                )}
              </div>
              <p className="hint">
                Pick one or more members. Their ownership shares, business capital, loans and
                policies are combined in this view.
              </p>
            </fieldset>
            {formError && <ErrorNote message={formError} />}
            {notice && <Notice>{notice}</Notice>}
            <div className="form-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Saving…' : editingId !== null ? 'Save changes' : 'Add view'}
              </button>
              {editingId !== null && (
                <button type="button" className="btn-quiet" onClick={resetForm} disabled={busy}>
                  Cancel
                </button>
              )}
            </div>
          </form>
          ) : (
            <p className="hint">Only household admins can create or edit custom views.</p>
          )}
        </>
      )}
    </section>
  );
}

function latestByOwner(incomes: Income[]): Record<string, Income> {
  const map: Record<string, Income> = {};
  for (const income of incomes) {
    if (income.owner === null) continue;
    const key = income.owner.toLowerCase();
    if (!(key in map)) map[key] = income;
  }
  return map;
}

function IncomeSection() {
  const [selectedMonth, setSelectedMonth] = useState<string>(() => currentMonthKolkata());
  const { data, loading, error, reload } = useApi<{
    owners: Owner[];
    incomes: Income[];
    entries: IncomeEntry[];
  }>(
    async () => {
      const [owners, incomes, entries] = await Promise.all([
        api.listOwners(),
        api.listIncome(),
        api.listIncomeEntries(),
      ]);
      return { owners, incomes, entries };
    },
    [],
  );
  const [liveIncomes, setLiveIncomes] = useState<Income[] | null>(null);
  const [liveEntries, setLiveEntries] = useState<IncomeEntry[] | null>(null);
  const activeOwners = (data?.owners ?? []).filter((owner) => owner.active);
  const incomes = liveIncomes ?? data?.incomes ?? [];
  const entries = liveEntries ?? data?.entries ?? [];

  const refreshIncome = useCallback(async () => {
    try {
      const [nextIncomes, nextEntries] = await Promise.all([
        api.listIncome(),
        api.listIncomeEntries(),
      ]);
      setLiveIncomes(nextIncomes);
      setLiveEntries(nextEntries);
    } catch {
      // Keep the current rendered state; the next full reload will recover.
    }
  }, []);

  useEffect(() => {
    const onChange = () => {
      setLiveIncomes(null);
      setLiveEntries(null);
      reload();
    };
    window.addEventListener('wt:owners-changed', onChange);
    return () => window.removeEventListener('wt:owners-changed', onChange);
  }, [reload]);

  return (
    <section className="section" id="income">
      <h2 className="serif" tabIndex={-1}>Monthly income</h2>
      <p className="section-intro muted">
        Latest monthly take-home pay per family member for savings rate and EMI ratio.
      </p>
      {loading ? (
        <Loading label="Loading income…" />
      ) : error ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : activeOwners.length === 0 ? (
        <p className="muted">
          Add a family member above, then set their monthly take-home income here.
        </p>
      ) : (
        <>
          <IncomeForm owners={activeOwners} incomes={incomes} onChanged={() => void refreshIncome()} />
          <IncomeEntriesPanel
            month={selectedMonth}
            onMonthChange={setSelectedMonth}
            owners={activeOwners}
            incomes={incomes}
            entries={entries}
            onChanged={() => void refreshIncome()}
          />
        </>
      )}
    </section>
  );
}

function IncomeForm({
  owners,
  incomes,
  onChanged,
}: {
  owners: Owner[];
  incomes: Income[];
  onChanged: () => void;
}) {
  const month = currentMonthKolkata();
  const latest = latestByOwner(incomes);
  const [values, setValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const owner of owners) {
      const last = latest[owner.name.toLowerCase()];
      initial[owner.name] = last ? paiseToRupeesInput(last.take_home_paise) : '';
    }
    return initial;
  });
  const [saved, setSaved] = useState<Record<string, Income>>(() => ({ ...latest }));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const nextLatest = latestByOwner(incomes);
    setSaved(nextLatest);
    setValues((previous) => {
      const next: Record<string, string> = { ...previous };
      for (const owner of owners) {
        const key = owner.name.toLowerCase();
        const prevSaved = saved[key];
        const fresh = nextLatest[key];
        if (
          prevSaved?.month !== fresh?.month ||
          prevSaved?.take_home_paise !== fresh?.take_home_paise
        ) {
          next[owner.name] = fresh ? paiseToRupeesInput(fresh.take_home_paise) : '';
        }
      }
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incomes]);

  const totalPaise = owners.reduce((sum, owner) => {
    const raw = (values[owner.name] ?? '').trim();
    if (raw === '') return sum;
    const paise = rupeesToPaise(raw);
    return paise !== null && paise >= 0 ? sum + paise : sum;
  }, 0);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    const entries: { name: string; paise: number }[] = [];
    for (const owner of owners) {
      const raw = (values[owner.name] ?? '').trim();
      if (raw === '') continue;
      const paise = rupeesToPaise(raw);
      if (paise === null || paise < 0) {
        setError(
          `Enter ${owner.name}'s monthly income in rupees, for example 50000, or leave it blank.`,
        );
        return;
      }
      entries.push({ name: owner.name, paise });
    }
    if (entries.length === 0) {
      setError("Enter at least one family member's take-home income.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const nextSaved = { ...saved };
      for (const entry of entries) {
        const result = await api.putIncome(month, entry.paise, entry.name);
        nextSaved[entry.name.toLowerCase()] = result;
      }
      setSaved(nextSaved);
      const names = entries.map((entry) => entry.name).join(', ');
      setNotice(`Take-home income saved for ${formatMonth(month)} (${names}).`);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form settings-form" onSubmit={handleSubmit} noValidate>
      <div className="form-grid">
        {owners.map((owner, index) => {
          const last = saved[owner.name.toLowerCase()];
          const hint = last
            ? last.month === month
              ? `Saving updates ${formatMonth(month)}.`
              : `Last recorded for ${formatMonth(last.month)}. Saving stores this for ${formatMonth(month)}.`
            : `No income recorded yet. Saving stores it for ${formatMonth(month)}.`;
          return (
            <Field
              key={owner.id}
              label={`${owner.name}: take-home (₹)`}
              htmlFor={`income-owner-${index}`}
              hint={hint}
            >
              <input
                id={`income-owner-${index}`}
                className="input fig"
                type="text"
                inputMode="decimal"
                value={values[owner.name] ?? ''}
                onChange={(event) =>
                  setValues((previous) => ({ ...previous, [owner.name]: event.target.value }))
                }
                placeholder="e.g. 50000"
                autoComplete="off"
              />
            </Field>
          );
        })}
      </div>
      <p className="hint form-hint">
        <strong>Total monthly take-home: {formatInr(totalPaise)}</strong> for {formatMonth(month)}.
      </p>
      {error && <ErrorNote message={error} />}
      {notice && <Notice>{notice}</Notice>}
      <div className="form-actions">
        <button type="submit" className="btn" disabled={busy}>
          {busy ? 'Saving income…' : 'Save income'}
        </button>
      </div>
    </form>
  );
}

function validateExpenseCategoryName(
  raw: string,
  categories: readonly ExpenseCategory[],
  excludeId?: number,
): string | null {
  const name = raw.trim();
  if (!name) return 'Category name is required.';
  if (name.length > 80) return 'Category name must be at most 80 characters.';
  const duplicate = categories.some(
    (category) =>
      category.id !== excludeId &&
      category.name.trim().toLowerCase() === name.toLowerCase(),
  );
  if (duplicate) return `Expense category "${name}" already exists.`;
  return null;
}

function parseBudgetInput(raw: string): { paise: number | null; error: string | null } {
  if (!raw.trim()) return { paise: null, error: null };
  const paise = rupeesToPaise(raw);
  if (paise === null) {
    return { paise: null, error: 'Enter a valid rupee amount, for example 5000.' };
  }
  if (paise < 0) {
    return { paise: null, error: 'Budget must be 0 or more.' };
  }
  return { paise, error: null };
}

function ExpenseCategoriesSection() {
  const { data, loading, error, reload } = useApi<ExpenseCategory[]>(
    () => api.listExpenseCategories(),
    [],
  );
  const [newName, setNewName] = useState('');
  const [newBucket, setNewBucket] = useState<ExpenseBucket>('needs');
  const [busyId, setBusyId] = useState<number | 'new' | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<number | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [renameError, setRenameError] = useState<string | null>(null);
  const [budgetEditId, setBudgetEditId] = useState<number | null>(null);
  const [budgetValue, setBudgetValue] = useState('');
  const [budgetError, setBudgetError] = useState<string | null>(null);
  const [budgetErrorId, setBudgetErrorId] = useState<number | null>(null);
  const [addBudgetOpen, setAddBudgetOpen] = useState(false);
  const [addBudgetCategoryId, setAddBudgetCategoryId] = useState<string>('');
  const [addBudgetAmount, setAddBudgetAmount] = useState('');
  const [addBudgetError, setAddBudgetError] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [noticeFocusTick, setNoticeFocusTick] = useState(0);
  const deleteTriggerRef = useRef<HTMLElement | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);
  const budgetInputRef = useRef<HTMLInputElement | null>(null);
  const addBudgetSelectRef = useRef<HTMLSelectElement | null>(null);
  const addBudgetTriggerRef = useRef<HTMLButtonElement | null>(null);
  const renameTriggerRefs = useRef(new Map<number, HTMLButtonElement>());
  const budgetTriggerRefs = useRef(new Map<number, HTMLButtonElement>());
  const pendingEditorFocusRef = useRef<
    { kind: 'rename' | 'budget'; id: number } | { kind: 'add-budget' } | null
  >(null);

  const categories = data ?? [];
  const confirmDelete = categories.find((category) => category.id === confirmDeleteId) ?? null;

  const trackedBudgetedCategories = categories.filter(
    (category) =>
      isBudgetTrackedBucket(category.bucket) && category.monthly_budget_paise !== null,
  );
  const staleExcludedBudgetCategories = categories.filter(
    (category) =>
      !isBudgetTrackedBucket(category.bucket) && category.monthly_budget_paise !== null,
  );
  const budgetedCategories = [
    ...trackedBudgetedCategories,
    ...staleExcludedBudgetCategories,
  ];
  const unbudgetedEligibleCategories = categories.filter(
    (category) =>
      isBudgetTrackedBucket(category.bucket) && category.monthly_budget_paise === null,
  );
  const totalBudgetPaise = trackedBudgetedCategories.reduce(
    (sum, category) => sum + (category.monthly_budget_paise ?? 0),
    0,
  );
  const selectedAddBudgetCategoryId = unbudgetedEligibleCategories.some(
    (category) => String(category.id) === addBudgetCategoryId,
  )
    ? addBudgetCategoryId
    : unbudgetedEligibleCategories[0]
      ? String(unbudgetedEligibleCategories[0].id)
      : '';

  useEffect(() => {
    if (renamingId !== null) renameInputRef.current?.focus();
  }, [renamingId]);

  useEffect(() => {
    if (budgetEditId !== null) budgetInputRef.current?.focus();
  }, [budgetEditId]);

  useEffect(() => {
    if (addBudgetOpen) addBudgetSelectRef.current?.focus();
  }, [addBudgetOpen]);

  useEffect(() => {
    if (noticeFocusTick === 0) return;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById('expense-category-notice')?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [noticeFocusTick]);

  useEffect(() => {
    const pending = pendingEditorFocusRef.current;
    if (!pending) return;
    if (pending.kind === 'rename' && renamingId === null) {
      pendingEditorFocusRef.current = null;
      renameTriggerRefs.current.get(pending.id)?.focus();
    } else if (pending.kind === 'budget' && budgetEditId === null) {
      pendingEditorFocusRef.current = null;
      budgetTriggerRefs.current.get(pending.id)?.focus();
    } else if (pending.kind === 'add-budget' && !addBudgetOpen) {
      pendingEditorFocusRef.current = null;
      if (addBudgetTriggerRef.current && !addBudgetTriggerRef.current.disabled) {
        addBudgetTriggerRef.current.focus();
      } else {
        document.getElementById('expense-category-notice')?.focus({ preventScroll: true });
      }
    }
  }, [renamingId, budgetEditId, addBudgetOpen]);

  async function handleAddCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busyId !== null) return;
    setNotice(null);
    setActionError(null);
    setCreateError(null);

    const name = newName.trim();
    const nameError = validateExpenseCategoryName(name, categories);
    if (nameError) {
      setCreateError(nameError);
      return;
    }

    setBusyId('new');
    try {
      await api.createExpenseCategory({
        name,
        bucket: newBucket,
        monthly_budget_paise: null,
      });
      setNewName('');
      setNotice(`Category "${name}" added as ${BUCKET_LABELS[newBucket]}.`);
      reload();
    } catch (err) {
      setCreateError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  function openAddBudget() {
    if (unbudgetedEligibleCategories.length === 0) return;
    pendingEditorFocusRef.current = null;
    setAddBudgetCategoryId(String(unbudgetedEligibleCategories[0].id));
    setAddBudgetAmount('');
    setAddBudgetError(null);
    setBudgetEditId(null);
    setBudgetError(null);
    setBudgetErrorId(null);
    setNotice(null);
    setActionError(null);
    setAddBudgetOpen(true);
  }

  function closeAddBudget() {
    pendingEditorFocusRef.current = { kind: 'add-budget' };
    setAddBudgetOpen(false);
    setAddBudgetAmount('');
    setAddBudgetError(null);
  }

  async function handleAddBudgetSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busyId !== null) return;
    setNotice(null);
    setActionError(null);
    setAddBudgetError(null);

    const targetId = Number(selectedAddBudgetCategoryId);
    const category = unbudgetedEligibleCategories.find((item) => item.id === targetId);
    if (!category) {
      setAddBudgetError('Choose a Needs or Wants category.');
      return;
    }
    if (!addBudgetAmount.trim()) {
      setAddBudgetError('Enter a valid rupee amount, for example 5000.');
      return;
    }
    const parsed = parseBudgetInput(addBudgetAmount);
    if (parsed.error || parsed.paise === null) {
      setAddBudgetError(parsed.error ?? 'Enter a valid rupee amount, for example 5000.');
      return;
    }

    setBusyId(category.id);
    try {
      await api.updateExpenseCategory(category.id, { monthly_budget_paise: parsed.paise });
      setNotice(`Set monthly budget for "${category.name}" to ${formatInr(parsed.paise)}.`);
      const remainingAfterSave = unbudgetedEligibleCategories.length - 1;
      if (remainingAfterSave > 0) {
        pendingEditorFocusRef.current = { kind: 'add-budget' };
      } else {
        setNoticeFocusTick((tick) => tick + 1);
      }
      setAddBudgetOpen(false);
      setAddBudgetAmount('');
      setAddBudgetCategoryId('');
      reload();
    } catch (err) {
      setAddBudgetError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function handleBucketChange(category: ExpenseCategory, bucket: ExpenseBucket) {
    if (category.bucket === bucket || busyId !== null) return;
    setBusyId(category.id);
    setNotice(null);
    setActionError(null);
    pendingEditorFocusRef.current = null;
    if (renamingId === category.id) {
      setRenamingId(null);
      setRenameError(null);
    }
    if (budgetEditId === category.id) {
      setBudgetEditId(null);
      setBudgetError(null);
      setBudgetErrorId(null);
    }
    try {
      await api.updateExpenseCategory(category.id, { bucket });
      setNotice(`Moved "${category.name}" to ${BUCKET_LABELS[bucket]}.`);
      reload();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  function startRename(category: ExpenseCategory) {
    pendingEditorFocusRef.current = null;
    setRenamingId(category.id);
    setRenameValue(category.name);
    setRenameError(null);
    setBudgetEditId(null);
    setBudgetError(null);
    setBudgetErrorId(null);
    setConfirmDeleteId(null);
    setDeleteError(null);
    setNotice(null);
    setActionError(null);
  }

  async function handleRename(event: FormEvent<HTMLFormElement>, category: ExpenseCategory) {
    event.preventDefault();
    if (busyId !== null) return;
    setNotice(null);
    setActionError(null);
    setRenameError(null);
    const nameError = validateExpenseCategoryName(renameValue, categories, category.id);
    if (nameError) {
      setRenameError(nameError);
      return;
    }
    const name = renameValue.trim();
    if (name === category.name) {
      pendingEditorFocusRef.current = { kind: 'rename', id: category.id };
      setRenamingId(null);
      setRenameValue('');
      return;
    }
    setBusyId(category.id);
    try {
      await api.updateExpenseCategory(category.id, { name });
      setNotice(`Renamed "${category.name}" to "${name}".`);
      pendingEditorFocusRef.current = { kind: 'rename', id: category.id };
      setRenamingId(null);
      setRenameValue('');
      reload();
    } catch (err) {
      setRenameError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  function startBudgetEdit(category: ExpenseCategory) {
    pendingEditorFocusRef.current = null;
    setAddBudgetOpen(false);
    setAddBudgetError(null);
    setBudgetEditId(category.id);
    setBudgetValue(
      category.monthly_budget_paise !== null
        ? paiseToRupeesInput(category.monthly_budget_paise)
        : '',
    );
    setBudgetError(null);
    setBudgetErrorId(null);
    setRenamingId(null);
    setRenameError(null);
    setConfirmDeleteId(null);
    setDeleteError(null);
    setNotice(null);
    setActionError(null);
  }

  async function saveBudget(category: ExpenseCategory, rawValue: string) {
    if (busyId !== null) return;
    setNotice(null);
    setActionError(null);
    setBudgetError(null);
    setBudgetErrorId(null);
    const parsed = parseBudgetInput(rawValue);
    if (parsed.error) {
      setBudgetError(parsed.error);
      setBudgetErrorId(category.id);
      return;
    }
    setBusyId(category.id);
    try {
      await api.updateExpenseCategory(category.id, { monthly_budget_paise: parsed.paise });
      setNotice(
        parsed.paise === null
          ? `Cleared monthly budget for "${category.name}".`
          : `Set monthly budget for "${category.name}" to ${formatInr(parsed.paise)}.`,
      );
      if (parsed.paise !== null && isBudgetTrackedBucket(category.bucket)) {
        pendingEditorFocusRef.current = { kind: 'budget', id: category.id };
      } else {
        setNoticeFocusTick((tick) => tick + 1);
      }
      setBudgetEditId(null);
      setBudgetValue('');
      reload();
    } catch (err) {
      setBudgetError(errorMessage(err));
      setBudgetErrorId(category.id);
    } finally {
      setBusyId(null);
    }
  }

  async function handleBudgetSubmit(
    event: FormEvent<HTMLFormElement>,
    category: ExpenseCategory,
  ) {
    event.preventDefault();
    await saveBudget(category, budgetValue);
  }

  async function handleBudgetClear(category: ExpenseCategory) {
    setBudgetValue('');
    await saveBudget(category, '');
  }

  function startDelete(category: ExpenseCategory, trigger: HTMLElement) {
    pendingEditorFocusRef.current = null;
    deleteTriggerRef.current = trigger;
    setConfirmDeleteId(category.id);
    setDeleteError(null);
    setRenamingId(null);
    setRenameError(null);
    setBudgetEditId(null);
    setBudgetError(null);
    setBudgetErrorId(null);
    setNotice(null);
    setActionError(null);
  }

  function cancelDelete() {
    setConfirmDeleteId(null);
    setDeleteError(null);
  }

  async function handleDelete(category: ExpenseCategory) {
    if (busyId !== null) return;
    setBusyId(category.id);
    setNotice(null);
    setActionError(null);
    setDeleteError(null);
    try {
      await api.deleteExpenseCategory(category.id);
      setNotice(`Deleted category "${category.name}".`);
      setConfirmDeleteId(null);
      setDeleteError(null);
      setNoticeFocusTick((tick) => tick + 1);
      reload();
    } catch (err) {
      setDeleteError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="section" id="expense-categories">
      <h2 className="serif" tabIndex={-1}>
        Expense categories
      </h2>
      <p className="section-intro muted">
        Set monthly budgets for key spending categories and organize how expenses are classified.
      </p>

      {actionError && <ErrorNote message={actionError} />}
      {notice && <Notice id="expense-category-notice">{notice}</Notice>}

      {loading && data === null ? (
        <Loading label="Loading expense categories…" />
      ) : error && data === null ? (
        <ErrorBlock message={error} onRetry={reload} />
      ) : (
        <div className="exp-settings-stack">
          <div className="exp-subsection" aria-labelledby="monthly-budgets-heading">
            <div className="exp-subsection-head">
              <div>
                <h3 id="monthly-budgets-heading" className="exp-subsection-title">
                  Monthly budgets
                </h3>
                <p className="exp-subsection-desc muted">
                  Targets apply to Needs and Wants categories and appear in Reports.
                </p>
              </div>
              {unbudgetedEligibleCategories.length > 0 && !addBudgetOpen && (
                <button
                  ref={addBudgetTriggerRef}
                  type="button"
                  className="btn btn-sm exp-budget-add-trigger"
                  onClick={openAddBudget}
                  disabled={busyId !== null}
                >
                  + Add budget
                </button>
              )}
            </div>

            {addBudgetOpen && (
              <form
                className="exp-budget-add-form"
                onSubmit={(event) => void handleAddBudgetSubmit(event)}
                noValidate
              >
                <div className="exp-budget-add-fields">
                  <Field label="Budget category" htmlFor="add-budget-category">
                    <select
                      ref={addBudgetSelectRef}
                      id="add-budget-category"
                      className="input"
                      value={selectedAddBudgetCategoryId}
                      disabled={busyId !== null}
                      onChange={(event) => setAddBudgetCategoryId(event.target.value)}
                    >
                      {unbudgetedEligibleCategories.map((cat) => (
                        <option key={cat.id} value={cat.id}>
                          {cat.name} ({BUCKET_LABELS[cat.bucket]})
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Monthly budget (₹)" htmlFor="add-budget-amount">
                    <input
                      id="add-budget-amount"
                      className="input fig"
                      type="text"
                      inputMode="decimal"
                      placeholder="e.g. 5000"
                      value={addBudgetAmount}
                      disabled={busyId !== null}
                      onChange={(event) => setAddBudgetAmount(event.target.value)}
                    />
                  </Field>
                </div>
                {addBudgetError && <ErrorNote message={addBudgetError} />}
                <div className="exp-cat-inline-actions">
                  <button type="submit" className="btn btn-sm" disabled={busyId !== null}>
                    {busyId !== null ? 'Saving…' : 'Save budget'}
                  </button>
                  <button
                    type="button"
                    className="btn-quiet btn-sm"
                    onClick={closeAddBudget}
                    disabled={busyId !== null}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {budgetedCategories.length === 0 ? (
              <p className="exp-budget-empty muted">No monthly budgets set yet.</p>
            ) : (
              <ul className="exp-budget-settings-list">
                {budgetedCategories.map((cat) => {
                  const budgetTracked = isBudgetTrackedBucket(cat.bucket);
                  const isEditingBudget = budgetEditId === cat.id && budgetTracked;
                  return (
                    <li
                      className={`exp-budget-setting-row${budgetTracked ? '' : ' is-ignored'}`}
                      key={cat.id}
                    >
                      {!budgetTracked ? (
                        <>
                          <div className="exp-budget-setting-main">
                            <div className="exp-budget-setting-title-row">
                              <span className="exp-budget-setting-name">{cat.name}</span>
                              <span className={`exp-bucket-pill is-${cat.bucket}`}>
                                {BUCKET_LABELS[cat.bucket]}
                              </span>
                            </div>
                            <p className="exp-budget-setting-ignored">
                              Saved budget {formatInr(cat.monthly_budget_paise ?? 0)} is ignored
                              for {BUCKET_LABELS[cat.bucket]} categories; budgets apply to Needs
                              and Wants only.
                            </p>
                          </div>
                          <div className="exp-budget-setting-actions">
                            <button
                              type="button"
                              className="lnk-btn danger-text"
                              aria-label={`Clear saved budget for ${cat.name}`}
                              onClick={() => void handleBudgetClear(cat)}
                              disabled={busyId !== null}
                            >
                              Clear saved budget
                            </button>
                          </div>
                          {budgetError && budgetErrorId === cat.id && (
                            <div className="exp-budget-setting-error">
                              <ErrorNote message={budgetError} />
                            </div>
                          )}
                        </>
                      ) : isEditingBudget ? (
                        <form
                          className="exp-cat-budget-form"
                          onSubmit={(event) => void handleBudgetSubmit(event, cat)}
                          noValidate
                        >
                          <div className="exp-budget-setting-title-row">
                            <span className="exp-budget-setting-name">{cat.name}</span>
                            <span className={`exp-bucket-pill is-${cat.bucket}`}>
                              {BUCKET_LABELS[cat.bucket]}
                            </span>
                          </div>
                          <Field
                            label={`Monthly budget (₹) for ${cat.name}`}
                            htmlFor={`expense-category-budget-${cat.id}`}
                            error={budgetErrorId === cat.id ? budgetError : null}
                          >
                            <input
                              ref={isEditingBudget ? budgetInputRef : undefined}
                              id={`expense-category-budget-${cat.id}`}
                              className="input fig"
                              type="text"
                              inputMode="decimal"
                              placeholder="Blank to clear budget"
                              value={budgetValue}
                              disabled={busyId === cat.id}
                              onChange={(event) => setBudgetValue(event.target.value)}
                            />
                          </Field>
                          <div className="exp-cat-inline-actions">
                            <button
                              type="submit"
                              className="btn btn-sm"
                              disabled={busyId !== null}
                            >
                              {busyId === cat.id ? 'Saving…' : 'Save budget'}
                            </button>
                            <button
                              type="button"
                              className="btn-quiet btn-sm"
                              onClick={() => {
                                pendingEditorFocusRef.current = { kind: 'budget', id: cat.id };
                                setBudgetEditId(null);
                                setBudgetError(null);
                                setBudgetErrorId(null);
                              }}
                              disabled={busyId === cat.id}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      ) : (
                        <>
                          <div className="exp-budget-setting-main">
                            <div className="exp-budget-setting-title-row">
                              <span className="exp-budget-setting-name">{cat.name}</span>
                              <span className={`exp-bucket-pill is-${cat.bucket}`}>
                                {BUCKET_LABELS[cat.bucket]}
                              </span>
                            </div>
                          </div>
                          <span className="exp-budget-setting-amount fig">
                            {formatInr(cat.monthly_budget_paise ?? 0)}
                          </span>
                          <div className="exp-budget-setting-actions">
                            <button
                              type="button"
                              ref={(element) => {
                                if (element) budgetTriggerRefs.current.set(cat.id, element);
                                else budgetTriggerRefs.current.delete(cat.id);
                              }}
                              className="lnk-btn"
                              aria-label={`Edit budget for ${cat.name}`}
                              onClick={() => startBudgetEdit(cat)}
                              disabled={busyId !== null}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="lnk-btn danger-text"
                              aria-label={`Remove budget for ${cat.name}`}
                              onClick={() => void handleBudgetClear(cat)}
                              disabled={busyId !== null}
                            >
                              Remove
                            </button>
                          </div>
                          {budgetError && budgetErrorId === cat.id && (
                            <div className="exp-budget-setting-error">
                              <ErrorNote message={budgetError} />
                            </div>
                          )}
                        </>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}

            {trackedBudgetedCategories.length > 0 && (
              <p className="exp-budget-total muted">
                Total monthly budget:{' '}
                <strong className="fig">{formatInr(totalBudgetPaise)}</strong> across{' '}
                {trackedBudgetedCategories.length}{' '}
                {trackedBudgetedCategories.length === 1 ? 'category' : 'categories'}
              </p>
            )}
          </div>

          <div className="exp-subsection" aria-labelledby="categories-list-heading">
            <div className="exp-subsection-head">
              <div>
                <h3 id="categories-list-heading" className="exp-subsection-title">
                  Categories
                </h3>
                <p className="exp-subsection-desc muted">
                  Manage names, buckets, and unused categories.
                </p>
              </div>
            </div>

            <form className="exp-cat-create" onSubmit={handleAddCategory} noValidate>
              <input
                type="text"
                className="input"
                placeholder="New category name"
                value={newName}
                maxLength={80}
                onChange={(event) => setNewName(event.target.value)}
                aria-label="New category name"
              />
              <select
                className="input"
                value={newBucket}
                onChange={(event) => setNewBucket(event.target.value as ExpenseBucket)}
                aria-label="New category bucket"
              >
                {EXPENSE_BUCKET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <button
                type="submit"
                className="btn"
                disabled={busyId !== null || !newName.trim()}
              >
                {busyId === 'new' ? 'Adding…' : 'Add category'}
              </button>
            </form>
            {createError && <ErrorNote message={createError} />}

            {categories.length === 0 ? (
              <p className="muted">No expense categories yet.</p>
            ) : (
              <div className="exp-cat-list">
                {categories.map((cat) => {
                  const isRenaming = renamingId === cat.id;
                  const isConfirmingDelete = confirmDeleteId === cat.id;
                  return (
                    <article className="exp-cat-row" key={cat.id}>
                      {isRenaming ? (
                        <form
                          className="exp-cat-rename-form"
                          onSubmit={(event) => void handleRename(event, cat)}
                          noValidate
                        >
                          <Field
                            label={`New name for ${cat.name}`}
                            htmlFor={`expense-category-rename-${cat.id}`}
                            error={renameError}
                          >
                            <input
                              ref={isRenaming ? renameInputRef : undefined}
                              id={`expense-category-rename-${cat.id}`}
                              className="input"
                              type="text"
                              maxLength={80}
                              value={renameValue}
                              disabled={busyId === cat.id}
                              onChange={(event) => setRenameValue(event.target.value)}
                            />
                          </Field>
                          <div className="exp-cat-inline-actions">
                            <button
                              type="submit"
                              className="btn btn-sm"
                              disabled={busyId !== null}
                            >
                              {busyId === cat.id ? 'Saving…' : 'Save name'}
                            </button>
                            <button
                              type="button"
                              className="btn-quiet btn-sm"
                              onClick={() => {
                                pendingEditorFocusRef.current = { kind: 'rename', id: cat.id };
                                setRenamingId(null);
                                setRenameError(null);
                              }}
                              disabled={busyId === cat.id}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      ) : (
                        <div className="exp-cat-item-line">
                          <span className="exp-cat-name">{cat.name}</span>
                          <div className="exp-cat-item-controls">
                            <select
                              className="input exp-cat-select"
                              aria-label={`Bucket for ${cat.name}`}
                              value={cat.bucket}
                              disabled={busyId === cat.id}
                              onChange={(event) =>
                                void handleBucketChange(cat, event.target.value as ExpenseBucket)
                              }
                            >
                              {EXPENSE_BUCKET_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </select>
                            <div className="exp-cat-row-actions">
                              <button
                                type="button"
                                ref={(element) => {
                                  if (element) renameTriggerRefs.current.set(cat.id, element);
                                  else renameTriggerRefs.current.delete(cat.id);
                                }}
                                className="lnk-btn"
                                aria-label={`Rename ${cat.name}`}
                                onClick={() => startRename(cat)}
                                disabled={busyId !== null}
                              >
                                Rename
                              </button>
                              <button
                                type="button"
                                className="lnk-btn danger-text"
                                aria-label={`Delete ${cat.name}`}
                                onClick={(event) => startDelete(cat, event.currentTarget)}
                                disabled={busyId !== null}
                              >
                                Delete
                              </button>
                            </div>
                          </div>
                        </div>
                      )}

                      {isConfirmingDelete && confirmDelete && (
                        <ConfirmPanel
                          title={`Delete expense category “${confirmDelete.name}”?`}
                          headingLevel={3}
                          className="panel confirm-panel confirm-panel-danger exp-cat-confirm"
                          onCancel={cancelDelete}
                          busy={busyId === confirmDelete.id}
                          returnFocusRef={deleteTriggerRef}
                        >
                          <p className="panel-intro">
                            This permanently removes the category. Categories still used by
                            expenses cannot be deleted.
                          </p>
                          {deleteError && <ErrorNote message={deleteError} />}
                          <div className="form-actions">
                            <button
                              type="button"
                              className="btn btn-danger"
                              onClick={() => void handleDelete(confirmDelete)}
                              disabled={busyId !== null}
                            >
                              {busyId === confirmDelete.id ? 'Deleting…' : 'Delete category'}
                            </button>
                            <button
                              type="button"
                              className="btn-quiet"
                              onClick={cancelDelete}
                              disabled={busyId !== null}
                            >
                              Cancel
                            </button>
                          </div>
                        </ConfirmPanel>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function MetalRatesSection({ isOwner }: { isOwner: boolean }) {
  const [latest, setLatest] = useState<MetalRates | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [values, setValues] = useState<MetalValues>(() => metalToValues(null));
  const [notice, setNotice] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNotice, setRefreshNotice] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const loadLatest = useCallback(async (showSpinner: boolean) => {
    if (showSpinner) setInitialLoading(true);
    setLoadError(null);
    try {
      const rate = await api.latestMetalRates();
      setLatest(rate);
      setValues(metalToValues(rate));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setLatest(null);
        setValues(metalToValues(null));
      } else if (!(err instanceof ApiError && err.status === 401)) {
        setLoadError(errorMessage(err));
      }
    } finally {
      if (showSpinner) setInitialLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLatest(true);
  }, [loadLatest]);

  async function refreshLive() {
    if (refreshing) return;
    setRefreshing(true);
    setRefreshNotice(null);
    setRefreshError(null);
    try {
      const rate = await api.refreshMetalRates();
      setLatest(rate);
      setValues(metalToValues(rate));
      setRefreshNotice(
        `Live rates refreshed from ${rate.source ?? 'the provider'}. Gold, silver and jewellery holdings were revalued.`,
      );
    } catch (err) {
      setRefreshError(errorMessage(err));
    } finally {
      setRefreshing(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setNotice(null);
    setFormError(null);
    const payload: MetalOverrideInput = {};
    for (const field of METAL_FIELDS) {
      const raw = values[field.key].trim().replace(/,/g, '');
      if (raw === '') continue;
      if (!/^\d+(\.\d+)?$/.test(raw) || Number(raw) <= 0) {
        setFormError(
          `Enter ${field.label.toLowerCase()} as a positive number in rupees, for example 7245.50.`,
        );
        return;
      }
      payload[field.key] = raw;
    }
    if (Object.keys(payload).length === 0) {
      setFormError('Enter at least one rate to save an override.');
      return;
    }
    setBusy(true);
    try {
      await api.setMetalOverride(payload);
      await loadLatest(false);
      setNotice('Metal rates saved as a manual override.');
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section" id="metal-rates">
      <h2 className="serif" tabIndex={-1}>Metal rates</h2>
      <p className="section-intro muted">
        Per-gram INR rates used to value gold, silver and platinum holdings. Refreshes daily at
        10:00 IST from GoodReturns (or spot when enabled).
      </p>

      {initialLoading ? (
        <Loading label="Loading metal rates…" />
      ) : (
        <>
          {loadError && <ErrorBlock message={loadError} onRetry={() => void loadLatest(true)} />}

          <div className="metal-latest">
            {latest ? (
              <>
                <dl className="kv settings-kv">
                  {METAL_FIELDS.map((field) => (
                    <div className="kv-row" key={field.key}>
                      <dt className="muted">{field.label}</dt>
                      <dd>
                        <span className="fig">{formatRateValue(latest[field.key])}</span>{' '}
                        <span className="muted small">per gram</span>
                      </dd>
                    </div>
                  ))}
                </dl>
                <p className="muted small metal-meta">
                  Source: {latest.source || 'Unknown'}
                  {latest.override ? ', manual override' : ''}. Retrieved{' '}
                  {formatDate(latest.fetched_at)}.
                </p>
              </>
            ) : (
              <p className="muted metal-empty">
                No metal rates recorded yet.{' '}
                {isOwner ? 'Refresh live rates or save a manual override below.' : 'A household admin can refresh rates.'}
              </p>
            )}
          </div>

          {isOwner ? (
            <>
              <div className="form-actions" style={{ marginTop: 12 }}>
                <button
                  type="button"
                  className="btn-quiet"
                  onClick={() => void refreshLive()}
                  disabled={refreshing}
                >
                  {refreshing ? 'Refreshing…' : 'Refresh live rates now'}
                </button>
              </div>
              {refreshError && <ErrorNote message={refreshError} />}
              {refreshNotice && <Notice>{refreshNotice}</Notice>}

              <form className="form metal-form" onSubmit={handleSubmit} noValidate>
            <h3 className="serif form-subhead">Manual override</h3>
            <p className="hint form-hint">
              Enter rates in rupees per gram. Leave a field blank to clear that rate. At least one
              rate is needed.
            </p>
            <div className="form-grid">
              {METAL_FIELDS.map((field) => (
                <Field
                  key={field.key}
                  label={`${field.label} (₹ per gram)`}
                  htmlFor={`metal-${field.key}`}
                >
                  <input
                    id={`metal-${field.key}`}
                    className="input fig"
                    type="text"
                    inputMode="decimal"
                    value={values[field.key]}
                    onChange={(event) =>
                      setValues((previous) => ({ ...previous, [field.key]: event.target.value }))
                    }
                    placeholder="e.g. 7245.50"
                    autoComplete="off"
                  />
                </Field>
              ))}
            </div>
            {formError && <ErrorNote message={formError} />}
            {notice && <Notice>{notice}</Notice>}
                <div className="form-actions">
                  <button type="submit" className="btn-quiet" disabled={busy}>
                    {busy ? 'Saving rates…' : 'Save metal rates'}
                  </button>
                </div>
              </form>
            </>
          ) : (
            <p className="hint">Only household admins can refresh or override metal rates.</p>
          )}
        </>
      )}
    </section>
  );
}
