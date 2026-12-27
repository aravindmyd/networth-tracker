import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ErrorNote, Field } from '../components/ui';
import { completeAuthNavigation, isBackendNavigationPath, safeNextPath } from '../navigation';

interface LocationState {
  from?: { pathname?: string; search?: string };
  signedOut?: boolean;
}

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as LocationState | null;
  const params = new URLSearchParams(location.search);
  const nextPath = safeNextPath(params.get('next'));
  const fromPath = state?.from?.pathname;
  const statePath = fromPath
    ? `${fromPath}${state?.from?.search ?? ''}`
    : null;
  const target = nextPath ?? safeNextPath(statePath) ?? '/';
  const justSignedOut = Boolean((location.state as LocationState | null)?.signedOut);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user && isBackendNavigationPath(target)) {
      window.location.replace(target);
    }
  }, [user, target]);

  useEffect(() => {
    if (user) return;
    let intended = justSignedOut;
    try {
      if (window.sessionStorage.getItem('wt.justSignedOut') === '1') {
        intended = true;
        window.sessionStorage.removeItem('wt.justSignedOut');
      }
    } catch {
      // Ignore storage failures; location state still covers the normal path.
    }
    if (intended) headingRef.current?.focus({ preventScroll: true });
  }, [justSignedOut, user]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!email.trim() || !password) {
      setError('Enter your email and password.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      completeAuthNavigation(target, navigate);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError('That email and password do not match. Try again.');
      } else {
        setError(errorMessage(err));
      }
      setBusy(false);
    }
  }

  if (user) {
    return isBackendNavigationPath(target) ? null : <Navigate to={target} replace />;
  }

  return (
    <main className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        <h1 ref={headingRef} tabIndex={-1} className="serif auth-title">
          Sign in
        </h1>
        <p className="auth-lede muted">A household ledger for net worth, assets, loans and insurance.</p>

        <form className="form auth-form" onSubmit={handleSubmit} noValidate>
          <Field label="Email" htmlFor="login-email">
            <input
              id="login-email"
              className="input"
              type="email"
              autoComplete="email"
              maxLength={254}
              spellCheck={false}
              autoCapitalize="none"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
            />
          </Field>
          <Field
            label="Password"
            htmlFor="login-password"
            hint="Older shorter passwords still work. If yours is weak, change it in Settings → Change password after signing in."
          >
            <input
              id="login-password"
              className="input"
              type="password"
              autoComplete="current-password"
              maxLength={128}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          {error && <ErrorNote message={error} />}
          <button type="submit" className="btn auth-submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
          <p className="auth-forgot">
            <Link
              to={
                nextPath
                  ? `/forgot-password?next=${encodeURIComponent(nextPath)}`
                  : '/forgot-password'
              }
              className="lnk"
            >
              Forgot password?
            </Link>
          </p>
        </form>

        <p className="auth-alt">
          First time here?{' '}
          <Link
            to={
              nextPath
                ? `/register?next=${encodeURIComponent(nextPath)}`
                : '/register'
            }
            className="lnk"
          >
            Create your household account
          </Link>
        </p>
        <p className="auth-alt">
          Joining someone&apos;s household? Use the invite link they shared with you.
        </p>
      </div>
    </main>
  );
}
