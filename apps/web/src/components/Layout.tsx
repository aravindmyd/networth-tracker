import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api, errorMessage, type ReminderNotification } from '../api';
import { useAuth } from '../auth';
import { useOwnerFilter } from '../ownerFilter';
import { useApi } from '../useApi';
import {
  IconAssets,
  IconBell,
  IconBusiness,
  IconChevronDown,
  IconDashboard,
  IconHistory,
  IconHome,
  IconInsurance,
  IconLoans,
  IconLogout,
  IconMoreHorizontal,
  IconPlus,
  IconSearch,
  IconSettings,
  LogoMark,
} from './icons';
import { ReminderList } from './Reminders';
import { SearchPalette } from './SearchPalette';
import { EmptyState, Sheet } from './ui';

const HOUSEHOLD_FILTER = '__household';

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', Icon: IconDashboard, end: true },
  { to: '/assets', label: 'Assets', Icon: IconAssets },
  { to: '/loans', label: 'Loans', Icon: IconLoans },
  { to: '/insurance', label: 'Insurance', Icon: IconInsurance },
  { to: '/businesses', label: 'Businesses', Icon: IconBusiness },
  { to: '/history', label: 'History', Icon: IconHistory },
  { to: '/settings', label: 'Settings', Icon: IconSettings },
];

function navClass({ isActive }: { isActive: boolean }): string {
  return `navlink${isActive ? ' current' : ''}`;
}

function mobileClass({ isActive }: { isActive: boolean }): string {
  return `mnav-item${isActive ? ' current' : ''}`;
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
  const [searchOpen, setSearchOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const notifRef = useRef<HTMLDivElement>(null);
  const userMenuRef = useRef<HTMLDivElement>(null);

  const currentOwnerValue = view ? `view:${view.id}` : (owner ?? HOUSEHOLD_FILTER);
  const moreActive = ['/businesses', '/history', '/settings'].some((path) =>
    location.pathname.startsWith(path),
  );
  const initial = (user?.name?.trim().charAt(0) || user?.email?.charAt(0) || 'A').toUpperCase();

  useEffect(() => {
    setMoreOpen(false);
    setNotifOpen(false);
    setUserMenuOpen(false);
    setSearchOpen(false);
  }, [location.pathname, location.search, location.hash]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setNotifOpen(false);
        setUserMenuOpen(false);
        setMoreOpen(false);
        setSearchOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    if (!notifOpen && !userMenuOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (notifOpen && !notifRef.current?.contains(target)) setNotifOpen(false);
      if (userMenuOpen && !userMenuRef.current?.contains(target)) setUserMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setNotifOpen(false);
        setUserMenuOpen(false);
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
      await logout();
      navigate('/login', { replace: true });
    } catch (err) {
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
      <aside className="sidebar">
        <Link to="/" className="brand" aria-label="Wealth Tracker dashboard">
          <LogoMark size={30} />
          <span>Wealth Tracker</span>
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV_ITEMS.map(({ to, label, Icon, end }) => (
            <NavLink key={to} to={to} end={end} className={navClass}>
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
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
            <div className="owner-select-wrap">
              <select
                className="owner-select"
                aria-label="Household view"
                value={currentOwnerValue}
                onChange={(event) => handleOwnerChange(event.target.value)}
              >
                <option value={HOUSEHOLD_FILTER}>Household</option>
                {owners
                  .filter((item) => item.active)
                  .map((item) => (
                    <option key={item.id} value={item.name}>
                      {item.name}
                    </option>
                  ))}
                {views.map((item) => (
                  <option key={`view-${item.id}`} value={`view:${item.id}`}>
                    {item.name}
                  </option>
                ))}
              </select>
              <IconChevronDown size={16} />
            </div>
          </div>

          <button
            type="button"
            className="topbar-search"
            aria-label="Search"
            onClick={() => {
              setNotifOpen(false);
              setUserMenuOpen(false);
              setSearchOpen(true);
            }}
          >
            <IconSearch size={16} />
            <span>Search</span>
            <kbd>⌘K</kbd>
          </button>

          <div className="topbar-actions">
            <div className="notif-wrap" ref={notifRef}>
              <button
                type="button"
                className={`topbar-icon${notifOpen ? ' is-open' : ''}`}
                aria-label="Notifications"
                aria-haspopup="dialog"
                aria-expanded={notifOpen}
                onClick={() => {
                  setUserMenuOpen(false);
                  setNotifOpen((open) => !open);
                }}
              >
                <IconBell size={19} />
              </button>
              {notifOpen && (
                <NotificationsPanel onNavigate={() => setNotifOpen(false)} />
              )}
            </div>

            <div className="user-menu-wrap" ref={userMenuRef}>
              <button
                type="button"
                className="avatar-btn"
                aria-label="Account menu"
                aria-haspopup="menu"
                aria-expanded={userMenuOpen}
                onClick={() => {
                  setNotifOpen(false);
                  setUserMenuOpen((open) => !open);
                }}
              >
                {initial}
              </button>
              {userMenuOpen && (
                <div className="popover-panel user-panel" role="menu" aria-label="Account">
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
                    <IconAssets size={16} /> Manage household views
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

        <main className="main">
          <Outlet />
        </main>
      </div>

      <nav className="mnav" aria-label="Primary">
        <NavLink to="/" end className={mobileClass}>
          <IconHome size={20} />
          <span>Home</span>
        </NavLink>
        <NavLink to="/assets" className={mobileClass}>
          <IconAssets size={20} />
          <span>Assets</span>
        </NavLink>
        <NavLink to="/loans" className={mobileClass}>
          <IconLoans size={20} />
          <span>Loans</span>
        </NavLink>
        <NavLink to="/insurance" className={mobileClass}>
          <IconInsurance size={20} />
          <span>Insurance</span>
        </NavLink>
        <button
          type="button"
          className={`mnav-item mnav-more${moreActive || moreOpen ? ' current' : ''}`}
          onClick={() => setMoreOpen(true)}
          aria-haspopup="dialog"
        >
          <IconMoreHorizontal size={20} />
          <span>More</span>
        </button>
      </nav>

      <Sheet open={moreOpen} title="More" onClose={() => setMoreOpen(false)}>
        <div className="sheet-section-label">Add new</div>
        <div className="sheet-list">
          <Link to="/assets?new=1" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconPlus size={17} /> Add asset
            </span>
          </Link>
          <Link to="/loans?new=1" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconPlus size={17} /> Add loan
            </span>
          </Link>
          <Link to="/insurance?new=1" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconPlus size={17} /> Add insurance policy
            </span>
          </Link>
          <Link
            to="/assets?category=business&new=1"
            className="sheet-item"
            onClick={() => setMoreOpen(false)}
          >
            <span className="sheet-item-main">
              <IconPlus size={17} /> Add business
            </span>
          </Link>
        </div>

        <div className="sheet-section-label">Explore</div>
        <div className="sheet-list">
          <Link to="/notifications" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconBell size={17} /> Notifications
            </span>
          </Link>
          <Link to="/businesses" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconBusiness size={17} /> Businesses
            </span>
          </Link>
          <Link to="/history" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconHistory size={17} /> History
            </span>
          </Link>
          <Link to="/settings" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconSettings size={17} /> Settings
            </span>
          </Link>
          <Link to="/settings#agent" className="sheet-item" onClick={() => setMoreOpen(false)}>
            <span className="sheet-item-main">
              <IconSettings size={17} /> Agent access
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
