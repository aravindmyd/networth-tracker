import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ErrorNote, Field } from '../components/ui';

interface LocationState {
  from?: { pathname?: string; search?: string };
}

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as LocationState | null;
  const fromPath = state?.from?.pathname;
  const target =
    fromPath && fromPath !== '/login' && fromPath !== '/register'
      ? `${fromPath}${state?.from?.search ?? ''}`
      : '/';

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
      navigate(target, { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError('That email and password do not match. Try again.');
      } else {
        setError(errorMessage(err));
      }
      setBusy(false);
    }
  }

  if (user) return <Navigate to={target} replace />;

  return (
    <div className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        <h1 className="serif auth-title">Sign in</h1>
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
        </form>

        <p className="auth-alt">
          First time here?{' '}
          <Link to="/register" className="lnk">
            Create your household account
          </Link>
        </p>
      </div>
    </div>
  );
}
