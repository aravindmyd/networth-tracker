import { useEffect, useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ErrorNote, Field } from '../components/ui';
import { completeAuthNavigation, isBackendNavigationPath, safeNextPath } from '../navigation';

export default function RegisterPage() {
  const { user, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const nextPath = safeNextPath(new URLSearchParams(location.search).get('next'));
  const target = nextPath ?? '/';

  const [householdName, setHouseholdName] = useState('');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (user && isBackendNavigationPath(target)) {
      window.location.replace(target);
    }
  }, [user, target]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!householdName.trim()) {
      setError('Enter a name for your household.');
      return;
    }
    if (!name.trim()) {
      setError('Enter your name.');
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError('Enter a valid email address.');
      return;
    }
    if (password.length < 12 || password.length > 128) {
      setError('Use a password between 12 and 128 characters.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await register({
        household_name: householdName.trim(),
        name: name.trim(),
        email: email.trim(),
        password,
      });
      completeAuthNavigation(target, navigate);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError('An account already exists for this ledger. Sign in instead.');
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
        <h1 className="serif auth-title">Create your household</h1>
        <p className="auth-lede muted">
          Set up the first account for this ledger. You can add assets, loans and policies once you
          are in.
        </p>

        <form className="form auth-form" onSubmit={handleSubmit} noValidate>
          <Field label="Household name" htmlFor="register-household">
            <input
              id="register-household"
              className="input"
              type="text"
              autoComplete="organization"
              value={householdName}
              onChange={(event) => setHouseholdName(event.target.value)}
              placeholder="e.g. Our family"
            />
          </Field>
          <Field label="Your name" htmlFor="register-name">
            <input
              id="register-name"
              className="input"
              type="text"
              autoComplete="name"
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Aravindh"
            />
          </Field>
          <Field label="Email" htmlFor="register-email">
            <input
              id="register-email"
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
            htmlFor="register-password"
            hint="12–128 characters. Avoid your name, email, or common passwords."
          >
            <input
              id="register-password"
              className="input"
              type="password"
              autoComplete="new-password"
              maxLength={128}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
          {error && <ErrorNote message={error} />}
          <button type="submit" className="btn auth-submit" disabled={busy}>
            {busy ? 'Creating account…' : 'Create account'}
          </button>
        </form>

        <p className="auth-alt">
          Already have an account?{' '}
          <Link
            to={
              nextPath
                ? `/login?next=${encodeURIComponent(nextPath)}`
                : '/login'
            }
            className="lnk"
          >
            Sign in
          </Link>
        </p>
        <p className="auth-alt">
          Invited to an existing household? Open the invite link an owner shared with you
          instead of creating a new household.
        </p>
      </div>
    </main>
  );
}
