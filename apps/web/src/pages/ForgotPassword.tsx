import { useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api, errorMessage } from '../api';
import { ErrorNote, Field, Notice } from '../components/ui';
import { safeNextPath } from '../navigation';

export default function ForgotPasswordPage() {
  const location = useLocation();
  const nextPath = safeNextPath(new URLSearchParams(location.search).get('next'));
  const loginLink = nextPath ? `/login?next=${encodeURIComponent(nextPath)}` : '/login';

  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [sentMessage, setSentMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError('Enter a valid email address.');
      return;
    }
    setBusy(true);
    try {
      const result = await api.requestPasswordReset({ email: email.trim() });
      setSentMessage(
        result.message ||
          'If an account exists for that email, a password reset link has been sent.',
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        <h1 className="serif auth-title">Forgot password</h1>
        <p className="auth-lede muted">
          Enter the email for your account and we will send a single-use link to reset your
          password.
        </p>

        {sentMessage ? (
          <div className="auth-form">
            <Notice>{sentMessage}</Notice>
            <p className="auth-lede muted">
              Check your inbox and spam folder. The link expires after a short time and can be
              used once. If email delivery is not configured for this ledger, ask the household
              admin to reset it.
            </p>
            <p className="auth-alt">
              <Link to={loginLink} className="lnk">
                Back to sign in
              </Link>
            </p>
          </div>
        ) : (
          <>
            <form className="form auth-form" onSubmit={handleSubmit} noValidate>
              <Field label="Email" htmlFor="forgot-email">
                <input
                  id="forgot-email"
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
              {error && <ErrorNote message={error} />}
              <button type="submit" className="btn auth-submit" disabled={busy}>
                {busy ? 'Sending reset link…' : 'Send reset link'}
              </button>
            </form>
            <p className="auth-alt">
              Remembered it?{' '}
              <Link to={loginLink} className="lnk">
                Back to sign in
              </Link>
            </p>
          </>
        )}
      </div>
    </main>
  );
}
