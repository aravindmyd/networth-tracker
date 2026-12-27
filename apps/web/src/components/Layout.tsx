import { useEffect, useRef, useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api, errorMessage, type ReminderNotification } from '../api';
import { useAuth } from '../auth';
import { focusAdjacentTabStop } from '../focus';
import { roleLabel } from '../labels';
import { hasOpenModal } from '../modalStack';
import {
  isNavHrefActive,
  NAV_GROUPS,
  QUICK_ADD_ITEMS,
  type NavIconKey,
} from '../navigation';
import { useOwnerFilter } from '../ownerFilter';
import { searchShortcutLabel } from '../searchPalette';
import {
  describeScopeBanner,
  isScopeChipVisible,
  isScopeFilteredPath,
  SCOPED_PAGES_LABEL,
} from '../scopeFilter';
import {
  countUpcomingAttention,
  UPCOMING_DAYS,
  upcomingBadgeAriaLabel,
  type UpcomingAttentionCounts,
} from '../upcoming';
import { useApi } from '../useApi';
import {
  IconAssets,
  IconBell,
  IconBusiness,
  IconChevronDown,
  IconChevronRight,
  IconDashboard,
  IconHistory,
  IconInsurance,
  IconKey,
  IconList,
  IconLoans,
  IconLogout,
  IconMoreHorizontal,
  IconPlus,
  IconSearch,
  IconSettings,
  IconTrendingUp,
  IconUsers,
  LogoMark,
} from './icons';
import { ReminderList } from './Reminders';
import { SearchPalette } from './SearchPalette';
import { EmptyState, Sheet } from './ui';

const HOUSEHOLD_FILTER = '__household';

const NAV_ICONS = {
  dashboard: IconDashboard,
  assets: IconAssets,
  loans: IconLoans,
  insurance: IconInsurance,
  business: IconBusiness,
  history: IconHistory,
  activity: IconList,
  notifications: IconBell,
  members: IconUsers,
  views: IconTrendingUp,
  settings: IconSettings,
} satisfies Record<NavIconKey, typeof IconDashboard>;

function navClass(active: boolean): string {
  return `navlink${active ? ' current' : ''}`;
}

function mobileClass(active: boolean): string {
  return `mnav-item${active ? ' current' : ''}`;
}

function NotificationsPanel({ onNavigate }: { onNavigate: () => void }) {
  const { data, loading, error, reload } = useApi<ReminderNotification[]>(
    () => api.listNotifications(8),
    [],
  );
  return (
    <div className="popover-panel notif-panel" role="dialog" aria-label="Notifications">
      <div className="popover-head">
        <strong>Notifications</strong>
        <Link to="/notifications" className="lnk small" onClick={onNavigate}>
          View all
        </Link>
      </div>
      {loading && !data && (
        <p className="popover-state muted" role="status">
          Loading reminders…
        </p>
      )}
      {error && (
        <div className="popover-state">
          <p className="field-error">{error}</p>
          <button type="button" className="lnk-btn" onClick={reload}>
            Try again
          </button>
        </div>
      )}
      {data && data.length === 0 && (
        <EmptyState title="No reminders yet">
          Daily reminders appear here at 08:00 IST. Upcoming EMIs, premiums and maturities
          are on the{' '}
          <Link to="/" className="lnk" onClick={onNavigate}>
            Dashboard
          </Link>
          .
        </EmptyState>
      )}
      {data && data.length > 0 && (
        <ReminderList items={data} compact onNavigate={onNavigate} />
      )}
    </div>
  );
}

/** App shell: 220px desktop sidebar, 56px header, mobile top bar and bottom navigation. */
export function Layout() {
  const { user, logout } = useAuth();
  const { owner, view, setOwner, setView, owners, views } = useOwnerFilter();
  const location = useLocation();
  const navigate = useNavigate();
  const [moreOpen, setMoreOpen] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const [dueCounts, setDueCounts] = useState<UpcomingAttentionCounts>({
    total: 0,
    overdue: 0,
    next7: 0,
    next30: 0,
  });
  const notifRef = useRef<HTMLDivElement>(null);
  const userMenuRef = useRef<HTMLDivElement>(null);
  const notifBtnRef = useRef<HTMLButtonElement>(null);
  const userBtnRef = useRef<HTMLButtonElement>(null);
  const mainRef = useRef<HTMLElement>(null);

  const currentOwnerValue = view ? `view:${view.id}` : (owner ?? HOUSEHOLD_FILTER);
  const activeOwners = owners.filter((item) => item.active);
  const isFiltered = Boolean(owner || view);
  const scopeSupported = isScopeFilteredPath(location.pathname);
  const showHouseholdChip = isScopeChipVisible(location.pathname) && !isFiltered;
  const scopeBanner = describeScopeBanner(location.pathname, owner, view?.name ?? null);
  const wealthActive = NAV_GROUPS.find((group) => group.id === 'wealth')!.items.some((item) =>
    isNavHrefActive(item.to, location),
  );
  const activityActive = isNavHrefActive('/history?tab=activity', location);
  const moreActive =
    !activityActive &&
    ['/history', '/notifications', '/settings'].some((path) => location.pathname.startsWith(path));
  const ownerWrapClass = isFiltered ? (scopeSupported ? ' is-active' : ' is-unapplied') : '';
  const initial = (user?.name?.trim().charAt(0) || user?.email?.charAt(0) || 'A').toUpperCase();

  useEffect(() => {
    setMoreOpen(false);
    setAddOpen(false);
    setNotifOpen(false);
    setUserMenuOpen(false);
    setSearchOpen(false);
  }, [location.pathname, location.search, location.hash]);

  useEffect(() => {
    let alive = true;
    api
      .listUpcoming(UPCOMING_DAYS)
      .then((items) => {
        if (!alive) return;
        setDueCounts(countUpcomingAttention(items));
      })
      .catch(() => {
        // Keep the bell unobtrusive if offline or unauthenticated.
      });
    return () => {
      alive = false;
    };
  }, [location.pathname]);

  // Move focus to the new page content on client-side navigation and reset scroll.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true });
    if (!location.hash) window.scrollTo(0, 0);
  }, [location.pathname]);

  function moveUserMenuFocus(direction: 1 | -1 | 'first' | 'last') {
    const items = Array.from(
      userMenuRef.current?.querySelectorAll<HTMLElement>(
        '[role="menuitem"]:not([disabled])',
      ) ?? [],
    );
    if (items.length === 0) return;
    const index = items.indexOf(document.activeElement as HTMLElement);
    const next =
      direction === 'first'
        ? 0
        : direction === 'last'
          ? items.length - 1
          : (index + direction + items.length) % items.length;
    items[next].focus();
  }

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k') return;
      if (searchOpen) {
        event.preventDefault();
        setSearchOpen(false);
        return;
      }
      // Never stack the search palette on top of a Sheet/dialog or action menu;
      // the current modal owns focus and Escape until it closes.
      if (
        hasOpenModal() ||
        document.querySelector('[aria-modal="true"], .action-menu')
      ) {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      setNotifOpen(false);
      setUserMenuOpen(false);
      setMoreOpen(false);
      setAddOpen(false);
      setSearchOpen(true);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [searchOpen]);

  useEffect(() => {
    if (!notifOpen && !userMenuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (notifOpen && !notifRef.current?.contains(target)) setNotifOpen(false);
      if (userMenuOpen && !userMenuRef.current?.contains(target)) setUserMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      if (notifOpen) {
        setNotifOpen(false);
        notifBtnRef.current?.focus();
      }
      if (userMenuOpen) {
        setUserMenuOpen(false);
        userBtnRef.current?.focus();
      }
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [notifOpen, userMenuOpen]);

  async function handleSignOut() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError(null);
    try {
      window.sessionStorage.setItem('wt.justSignedOut', '1');
    } catch {
      // Session storage can be unavailable; the location state still carries intent.
    }
    try {
      await logout();
      navigate('/login', { replace: true, state: { signedOut: true } });
    } catch (err) {
      try {
        window.sessionStorage.removeItem('wt.justSignedOut');
      } catch {
        // Ignore storage failures.
      }
      setSignOutError(errorMessage(err));
    } finally {
      setSigningOut(false);
    }
  }

  function handleOwnerChange(value: string) {
    if (value === HOUSEHOLD_FILTER) setOwner(null);
    else if (value.startsWith('view:')) setView(Number(value.slice('view:'.length)));
    else setOwner(value);
  }

  return (
    <div className="layout">
      <a
        href="#main-content"
        className="skip-link"
        onClick={(event) => {
          event.preventDefault();
          mainRef.current?.focus();
        }}
      >
        Skip to main content
      </a>
      <aside className="sidebar">
        <Link to="/" className="brand" aria-label="Wealth Tracker dashboard">
          <LogoMark size={30} />
          <span>Wealth Tracker</span>
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV_GROUPS.map((group) => (
            <div
              key={group.id}
              className="nav-group"
              role="group"
              aria-labelledby={`nav-group-${group.id}`}
            >
              <h2 className="nav-group-label" id={`nav-group-${group.id}`}>
                {group.label}
              </h2>
              <div className="nav-group-items">
                {group.items.map((item) => {
                  const Icon = NAV_ICONS[item.icon];
                  const active = isNavHrefActive(item.to, location);
                  return (
                    <Link
                      key={item.to}
                      to={item.to}
                      className={navClass(active)}
                      aria-current={active ? 'page' : undefined}
                    >
                      <Icon size={18} />
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        {user && (
          <div className="sidebar-foot">
            <span className="sidebar-avatar" aria-hidden="true">
              {initial}
            </span>
            <div className="sidebar-user">
              <div className="sidebar-name">{user.name}</div>
              <div className="sidebar-email">{user.email}</div>
            </div>
          </div>
        )}
      </aside>

      <div className="main-shell">
        <header className="topbar">
          <div className="topbar-left">
            <Link to="/" className="topbar-brand" aria-label="Wealth Tracker dashboard">
              <LogoMark size={26} />
              <span>Wealth Tracker</span>
            </Link>
            <div className={`owner-select-wrap${ownerWrapClass}`}>
              <select
                className="owner-select"
                aria-label="Household view"
                title={
                  scopeSupported
                    ? 'Filter figures and lists by household, family member or custom view'
                    : `This page shows household-wide data. Your selection applies on ${SCOPED_PAGES_LABEL}.`
                }
                value={currentOwnerValue}
                onChange={(event) => handleOwnerChange(event.target.value)}
              >
                <option value={HOUSEHOLD_FILTER}>Household</option>
                {activeOwners.length > 0 && (
                  <optgroup label="Family members">
                    {activeOwners.map((item) => (
                      <option key={item.id} value={item.name}>
                        {item.name}
                      </option>
                    ))}
                  </optgroup>
                )}
                {views.length > 0 && (
                  <optgroup label="Custom views">
                    {views.map((item) => (
                      <option key={`view-${item.id}`} value={`view:${item.id}`}>
                        {item.name}
                      </option>
                    ))}
                  </optgroup>
                )}
              </select>
              <IconChevronDown size={16} />
            </div>
            {showHouseholdChip && (
              <span
                className="owner-scope-tag"
                title="Showing household-wide figures. Use the household view selector to filter by family member or custom view."
              >
                Household-wide
              </span>
            )}
          </div>

          <button
            type="button"
            className="topbar-search"
            aria-keyshortcuts="Meta+K Control+K"
            onClick={() => {
              setNotifOpen(false);
              setUserMenuOpen(false);
              setMoreOpen(false);
              setAddOpen(false);
              setSearchOpen(true);
            }}
          >
            <IconSearch size={16} />
            <span>Search</span>
            <kbd>{searchShortcutLabel()}</kbd>
          </button>

          <div className="topbar-actions">
            <button
              type="button"
              className="topbar-icon topbar-search-mobile"
              aria-label="Search"
              aria-keyshortcuts="Meta+K Control+K"
              onClick={() => {
                setNotifOpen(false);
                setUserMenuOpen(false);
                setMoreOpen(false);
                setAddOpen(false);
                setSearchOpen(true);
              }}
            >
              <IconSearch size={19} />
            </button>

            <div className="notif-wrap" ref={notifRef}>
              <button
                ref={notifBtnRef}
                type="button"
                className={`topbar-icon${notifOpen ? ' is-open' : ''}`}
                aria-label={upcomingBadgeAriaLabel(dueCounts)}
                aria-haspopup="dialog"
                aria-expanded={notifOpen}
                onClick={() => {
                  setUserMenuOpen(false);
                  setNotifOpen((open) => !open);
                }}
              >
                <IconBell size={19} />
                {dueCounts.total > 0 && (
                  <span
                    className={`notif-badge${dueCounts.overdue > 0 ? ' is-overdue' : ''}`}
                    aria-hidden="true"
                  >
                    {dueCounts.total > 99 ? '99+' : dueCounts.total}
                  </span>
                )}
              </button>
              {notifOpen && (
                <NotificationsPanel onNavigate={() => setNotifOpen(false)} />
              )}
            </div>

            <div className="user-menu-wrap" ref={userMenuRef}>
              <button
                ref={userBtnRef}
                type="button"
                className="avatar-btn"
                aria-label="Account menu"
                aria-haspopup="menu"
                aria-expanded={userMenuOpen}
                onClick={() => {
                  setNotifOpen(false);
                  setUserMenuOpen((open) => !open);
                }}
                onKeyDown={(event) => {
                  if (event.key === 'ArrowDown') {
                    event.preventDefault();
                    if (!userMenuOpen) {
                      setNotifOpen(false);
                      setUserMenuOpen(true);
                    }
                    window.requestAnimationFrame(() => moveUserMenuFocus('first'));
                  } else if (event.key === 'ArrowUp') {
                    event.preventDefault();
                    if (!userMenuOpen) {
                      setNotifOpen(false);
                      setUserMenuOpen(true);
                    }
                    window.requestAnimationFrame(() => moveUserMenuFocus('last'));
                  } else if (event.key === 'Tab' && userMenuOpen) {
                    event.preventDefault();
                    const direction = event.shiftKey ? -1 : 1;
                    setUserMenuOpen(false);
                    focusAdjacentTabStop(userBtnRef.current, direction);
                  }
                }}
              >
                {initial}
              </button>
              {userMenuOpen && (
                <div
                  className="popover-panel user-panel"
                  role="menu"
                  aria-label="Account"
                  onKeyDown={(event) => {
                    if (event.key === 'ArrowDown') {
                      event.preventDefault();
                      moveUserMenuFocus(1);
                    } else if (event.key === 'ArrowUp') {
                      event.preventDefault();
                      moveUserMenuFocus(-1);
                    } else if (event.key === 'Home') {
                      event.preventDefault();
                      moveUserMenuFocus('first');
                    } else if (event.key === 'End') {
                      event.preventDefault();
                      moveUserMenuFocus('last');
                    } else if (event.key === 'Tab') {
                      event.preventDefault();
                      const direction = event.shiftKey ? -1 : 1;
                      setUserMenuOpen(false);
                      focusAdjacentTabStop(userBtnRef.current, direction);
                    }
                  }}
                >
                  <div className="user-panel-head">
                    <span className="avatar-btn avatar-large" aria-hidden="true">
                      {initial}
                    </span>
                    <div className="user-panel-text">
                      <strong>{user?.name ?? 'Account'}</strong>
                      <span>{user?.email}</span>
                    </div>
                  </div>
                  <Link to="/settings" className="user-panel-item" role="menuitem">
                    <IconSettings size={16} /> Settings
                  </Link>
                  <Link to="/settings#views" className="user-panel-item" role="menuitem">
                    <IconAssets size={16} /> Manage custom views
                  </Link>
                  <button
                    type="button"
                    className="user-panel-item"
                    role="menuitem"
                    onClick={() => void handleSignOut()}
                    disabled={signingOut}
                  >
                    <IconLogout size={16} /> {signingOut ? 'Signing out…' : 'Sign out'}
                  </button>
                  {signOutError && <p className="form-error">{signOutError}</p>}
                </div>
              )}
            </div>
          </div>
        </header>

        <main ref={mainRef} id="main-content" className="main" tabIndex={-1}>
          {scopeBanner && (
            <div
              className={`scope-banner ${
                scopeBanner.mode === 'active' ? 'is-active' : 'is-inactive'
              }`}
              role="status"
            >
              <div className="scope-banner-body">
                <span className="scope-banner-badge">{scopeBanner.badge}</span>
                <span className="scope-banner-text">{scopeBanner.message}</span>
              </div>
              <button
                type="button"
                className="scope-banner-reset"
                onClick={() => setOwner(null)}
              >
                {scopeBanner.mode === 'active' ? 'Reset to Household' : 'Switch to Household'}
              </button>
            </div>
          )}
          <Outlet />
        </main>
      </div>

      <nav className="mnav" aria-label="Primary">
        <Link
          to="/"
          className={mobileClass(isNavHrefActive('/', location))}
          aria-current={isNavHrefActive('/', location) ? 'page' : undefined}
        >
          <IconDashboard size={20} />
          <span>Home</span>
        </Link>
        <Link
          to="/assets"
          className={mobileClass(wealthActive)}
          aria-current={wealthActive ? 'page' : undefined}
        >
          <IconAssets size={20} />
          <span>Wealth</span>
        </Link>
        <button
          type="button"
          className={`mnav-item mnav-add${addOpen ? ' current' : ''}`}
          onClick={() => {
            setNotifOpen(false);
            setUserMenuOpen(false);
            setMoreOpen(false);
            setAddOpen(true);
          }}
          aria-haspopup="dialog"
          aria-expanded={addOpen}
        >
          <span className="mnav-add-icon" aria-hidden="true">
            <IconPlus size={18} />
          </span>
          <span>Add</span>
        </button>
        <Link
          to="/history?tab=activity"
          className={mobileClass(activityActive)}
          aria-current={activityActive ? 'page' : undefined}
        >
          <IconList size={20} />
          <span>Activity</span>
        </Link>
        <button
          type="button"
          className={`mnav-item mnav-more${moreActive || moreOpen ? ' current' : ''}`}
          onClick={() => {
            setNotifOpen(false);
            setUserMenuOpen(false);
            setAddOpen(false);
            setMoreOpen(true);
          }}
          aria-haspopup="dialog"
          aria-expanded={moreOpen}
        >
          <IconMoreHorizontal size={20} />
          <span>More</span>
        </button>
      </nav>

      <Sheet open={addOpen} title="Add new" onClose={() => setAddOpen(false)}>
        <div className="sheet-section-label">What would you like to add?</div>
        <div className="sheet-list sheet-list-last">
          {QUICK_ADD_ITEMS.map((item) => {
            const Icon = NAV_ICONS[item.icon];
            return (
              <Link
                key={item.to}
                to={item.to}
                className="sheet-item"
                onClick={() => setAddOpen(false)}
              >
                <span className="sheet-item-main">
                  <Icon size={17} /> {item.label}
                </span>
                <IconChevronRight size={16} />
              </Link>
            );
          })}
        </div>
      </Sheet>

      <Sheet open={moreOpen} title="More" onClose={() => setMoreOpen(false)}>
        {user && (
          <div className="sheet-account">
            <span className="sheet-account-avatar" aria-hidden="true">
              {initial}
            </span>
            <div className="sheet-account-text">
              <div className="sheet-account-name">
                <strong>{user.name}</strong>
                {user.role && <span className="tag">{roleLabel(user.role)}</span>}
              </div>
              <div className="sheet-account-email">{user.email}</div>
            </div>
          </div>
        )}

        <div className="sheet-section-label">Explore</div>
        <div className="sheet-list">
          <button
            type="button"
            className="sheet-item"
            onClick={() => {
              setMoreOpen(false);
              setSearchOpen(true);
            }}
          >
            <span className="sheet-item-main">
              <IconSearch size={17} /> Search
            </span>
          </button>
        </div>

        <div className="sheet-section-label">Wealth</div>
        <div className="sheet-list">
          <Link to="/loans" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconLoans size={17} /> Loans
            </span>
          </Link>
          <Link to="/insurance" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconInsurance size={17} /> Insurance
            </span>
          </Link>
          <Link to="/businesses" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconBusiness size={17} /> Businesses
            </span>
          </Link>
        </div>

        <div className="sheet-section-label">Records</div>
        <div className="sheet-list">
          <Link to="/history" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconHistory size={17} /> History
            </span>
          </Link>
          <Link to="/notifications" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconBell size={17} /> Notifications
            </span>
          </Link>
        </div>

        <div className="sheet-section-label">Household</div>
        <div className="sheet-list">
          <Link to="/settings#members" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconUsers size={17} /> Members
            </span>
          </Link>
          <Link to="/settings#views" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconTrendingUp size={17} /> Views
            </span>
          </Link>
          <Link to="/settings" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconSettings size={17} /> Settings
            </span>
          </Link>
          <Link to="/settings#agent" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconKey size={17} /> Agent access
              <span className="muted small">MCP endpoint</span>
            </span>
          </Link>
        </div>

        <div className="sheet-list sheet-list-last">
          <button
            type="button"
            className="sheet-item"
            onClick={() => void handleSignOut()}
            disabled={signingOut}
          >
            <span className="sheet-item-main">
              <IconLogout size={17} /> {signingOut ? 'Signing out…' : 'Sign out'}
            </span>
          </button>
        </div>
        {signOutError && <p className="form-error">{signOutError}</p>}
      </Sheet>

      {searchOpen && <SearchPalette open={searchOpen} onClose={() => setSearchOpen(false)} />}
    </div>
  );
}
