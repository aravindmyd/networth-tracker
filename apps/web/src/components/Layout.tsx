import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { errorMessage } from '../api';
import { useAuth } from '../auth';
import { useOwnerFilter } from '../ownerFilter';
import { ErrorNote, Sheet, Tabs, type TabOption } from './ui';

const HOUSEHOLD_FILTER = '__household';

const NAV_ITEMS: { to: string; label: string; end?: boolean }[] = [
  { to: '/', label: 'Dashboard', end: true },
  { to: '/assets', label: 'Assets' },
  { to: '/loans', label: 'Loans' },
  { to: '/insurance', label: 'Insurance' },
  { to: '/history', label: 'History' },
  { to: '/settings', label: 'Settings' },
];

function navClass({ isActive }: { isActive: boolean }): string {
  return `navlink${isActive ? ' current' : ''}`;
}

function mobileClass({ isActive }: { isActive: boolean }): string {
  return `mnav-item${isActive ? ' current' : ''}`;
}

/**
 * Global owner selector shown above every page. Dashboard, Assets, Loans and Insurance read the
 * selected member from OwnerFilterProvider; Household is the default (no member filter).
 */
function OwnerBar() {
  const { owner, view, setOwner, setView, owners, views } = useOwnerFilter();
  const options: TabOption<string>[] = [
    { value: HOUSEHOLD_FILTER, label: 'Household' },
    ...owners.filter((item) => item.active).map((item) => ({ value: item.name, label: item.name })),
    ...views.map((item) => ({ value: `view:${item.id}`, label: item.name })),
  ];
  const current = view ? `view:${view.id}` : (owner ?? HOUSEHOLD_FILTER);
  return (
    <div className="page owner-bar">
      <span className="label muted owner-bar-label">Viewing</span>
      <div className="owner-bar-tabs">
        <Tabs
          label="Owner filter"
          value={current}
          options={options}
          onChange={(value) => {
            if (value === HOUSEHOLD_FILTER) setOwner(null);
            else if (value.startsWith('view:')) setView(Number(value.slice('view:'.length)));
            else setOwner(value);
          }}
          bare
        />
      </div>
      <Link to="/settings#views" className="lnk owner-bar-manage">
        Manage views
      </Link>
    </div>
  );
}

/** App shell: desktop sidebar, mobile top bar + bottom nav, and the More / Add sheets. */
export function Layout() {
  const { user, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [moreOpen, setMoreOpen] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);

  // Close any open sheet after navigation.
  useEffect(() => {
    setMoreOpen(false);
    setAddOpen(false);
  }, [location.pathname, location.search, location.hash]);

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

  return (
    <div className="layout">
      <aside className="sidebar">
        <Link to="/" className="brand serif">
          Wealth Tracker
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV_ITEMS.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        {user && (
          <div className="sidebar-foot">
            <div className="sidebar-name">{user.name}</div>
            <div className="muted">{user.email}</div>
          </div>
        )}
      </aside>

      <div className="mobile-top">
        <Link to="/" className="brand serif">
          Wealth Tracker
        </Link>
        <button
          type="button"
          className="lnk-btn more-btn"
          onClick={() => {
            setAddOpen(false);
            setSignOutError(null);
            setMoreOpen(true);
          }}
          aria-haspopup="dialog"
        >
          More
        </button>
      </div>

      <main className="main">
        <OwnerBar />
        <Outlet />
      </main>

      <nav className="mnav" aria-label="Primary">
        <NavLink to="/" end className={mobileClass}>
          Home
        </NavLink>
        <NavLink to="/assets" className={mobileClass}>
          Assets
        </NavLink>
        <button
          type="button"
          className="mnav-add"
          aria-label="Add a new record"
          aria-haspopup="dialog"
          onClick={() => {
            setMoreOpen(false);
            setAddOpen(true);
          }}
        >
          +
        </button>
        <NavLink to="/loans" className={mobileClass}>
          Loans
        </NavLink>
        <NavLink to="/history" className={mobileClass}>
          History
        </NavLink>
      </nav>

      <Sheet open={addOpen} title="Add new" onClose={() => setAddOpen(false)}>
        <div className="sheet-list">
          <Link to="/assets?new=1" className="sheet-item" onClick={() => setAddOpen(false)}>
            Add asset
          </Link>
          <Link to="/loans?new=1" className="sheet-item" onClick={() => setAddOpen(false)}>
            Add loan
          </Link>
          <Link to="/insurance?new=1" className="sheet-item" onClick={() => setAddOpen(false)}>
            Add insurance policy
          </Link>
          <Link to="/loans" className="sheet-item" onClick={() => setAddOpen(false)}>
            Record a loan payment
          </Link>
        </div>
        <p className="sheet-note muted">
          New records are added to your household ledger straight away.
        </p>
      </Sheet>

      <Sheet open={moreOpen} title="More" onClose={() => setMoreOpen(false)}>
        <div className="sheet-list">
          <Link to="/insurance" className="sheet-item" onClick={() => setMoreOpen(false)}>
            Insurance
          </Link>
          <Link to="/settings" className="sheet-item" onClick={() => setMoreOpen(false)}>
            Settings
          </Link>
          <Link to="/settings#agent" className="sheet-item" onClick={() => setMoreOpen(false)}>
            Agent access
            <span className="muted small">MCP endpoint</span>
          </Link>
          <button type="button" className="sheet-item" disabled>
            Import data
            <span className="tag">Coming soon</span>
          </button>
          <button type="button" className="sheet-item" onClick={handleSignOut} disabled={signingOut}>
            {signingOut ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
        {signOutError && <ErrorNote message={signOutError} />}
      </Sheet>
    </div>
  );
}
