import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import {
  api,
  ApiError,
  errorMessage,
  forgetSession,
  hasSessionHint,
  rememberSession,
  setUnauthorizedHandler,
  type InviteAcceptInput,
  type RegisterInput,
  type User,
} from './api';

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  bootError: string | null;
  login: (email: string, password: string, totpCode?: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  acceptInvite: (input: InviteAcceptInput) => Promise<void>;
  logout: () => Promise<void>;
  clearUser: () => void;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [bootError, setBootError] = useState<string | null>(null);

  // Any 401 from a protected endpoint clears the user and stale readable hints;
  // RequireAuth then redirects to /login.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      forgetSession();
      setUser(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const result = await api.me();
      rememberSession(result.csrf_token);
      setUser(result.user);
      setBootError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        forgetSession();
        setUser(null);
      } else {
        setBootError(errorMessage(err));
      }
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const pathname = window.location.pathname;
    const protectedRoute =
      pathname === '/' ||
      [
        '/assets',
        '/loans',
        '/insurance',
        '/businesses',
        '/history',
        '/notifications',
        '/settings',
        '/oauth/consent',
      ].some((path) => pathname === path || pathname.startsWith(`${path}/`));
    // Skip the /auth/me probe on public/auth/not-found pages with no readable
    // hint. Known protected routes still probe so a valid HttpOnly session can
    // recover even if both readable hints were cleared.
    if (!protectedRoute && !hasSessionHint()) {
      setLoading(false);
      return;
    }
    refresh().finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  const login = useCallback(async (email: string, password: string, totpCode?: string) => {
    const result = await api.login({
      email,
      password,
      ...(totpCode ? { totp_code: totpCode } : {}),
    });
    rememberSession(result.csrf_token);
    setUser(result.user);
    setBootError(null);
  }, []);

  const register = useCallback(async (input: RegisterInput) => {
    const result = await api.register(input);
    rememberSession(result.csrf_token);
    setUser(result.user);
    setBootError(null);
  }, []);

  const acceptInvite = useCallback(async (input: InviteAcceptInput) => {
    const result = await api.acceptInvite(input);
    rememberSession(result.csrf_token);
    setUser(result.user);
    setBootError(null);
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    forgetSession();
    setUser(null);
  }, []);

  const clearUser = useCallback(() => {
    forgetSession();
    setUser(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      bootError,
      login,
      register,
      acceptInvite,
      logout,
      clearUser,
      refresh,
    }),
    [user, loading, bootError, login, register, acceptInvite, logout, clearUser, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}

function FullPageMessage({
  children,
  action,
}: {
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <main className="center-page">
      <div className="center-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        {children}
        {action && <div className="center-action">{action}</div>}
      </div>
    </main>
  );
}

/** Route guard: waits for /auth/me, then redirects unauthenticated visitors to /login. */
export function RequireAuth() {
  const { user, loading, bootError, refresh } = useAuth();
  const location = useLocation();
  const [retrying, setRetrying] = useState(false);

  async function retry() {
    setRetrying(true);
    await refresh();
    setRetrying(false);
  }

  if (loading) {
    return (
      <FullPageMessage>
        <p className="muted" role="status">
          Loading your ledger…
        </p>
      </FullPageMessage>
    );
  }

  if (bootError && !user) {
    return (
      <FullPageMessage
        action={
          <button type="button" className="btn-quiet" onClick={retry} disabled={retrying}>
            {retrying ? 'Trying again…' : 'Try again'}
          </button>
        }
      >
        <h1 className="serif center-title">We could not open your ledger</h1>
        <p className="muted" role="alert">
          {bootError}
        </p>
      </FullPageMessage>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  return <Outlet />;
}
