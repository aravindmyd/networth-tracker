import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ApiError, api, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ErrorNote, Field, Notice } from '../components/ui';
import { PASSWORD_POLICY_HINT, PasswordInput } from '../components/PasswordInput';
import { safeNextPath, stripQueryParam } from '../navigation';

const INVALID_LINK_MESSAGE = 'This password reset link is invalid or has expired.';

export default function ResetPasswordPage() {
  const location = useLocation();
  const { clearUser } = useAuth();
  // Capture the one-time token before scrubbing it from the address bar/history.
  const [token] = useState(
    () => new URLSearchParams(location.search).get('token') ?? '',
  );
  const [nextPath] = useState(() =>
    safeNextPath(new URLSearchParams(location.search).get('next')),
  );
  const loginLink = nextPath ? `/login?next=${encodeURIComponent(nextPath)}` : '/login';
  const requestLink = nextPath
    ? `/forgot-password?next=${encodeURIComponent(nextPath)}`
    : '/forgot-password';

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [invalid, setInvalid] = useState(!token);
  const [busy, setBusy] = useState(false);

  function scrubTokenFromUrl() {
    if (typeof window === 'undefined' || !window.location.search) return;
    const cleaned = stripQueryParam(window.location.href, 'token');
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (cleaned !== current) {
      window.history.replaceState(window.history.state, '', cleaned);
    }
  }

  useEffect(() => {
    scrubTokenFromUrl();
    const meta = document.createElement('meta');
    meta.name = 'referrer';
    meta.content = 'no-referrer';
    document.head.appendChild(meta);
    return () => {
      meta.remove();
    };
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    scrubTokenFromUrl();
    setError(null);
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
    setBusy(true);
    try {
      const result = await api.confirmPasswordReset({
        token,
        new_password: newPassword,
      });
      clearUser();
      setNewPassword('');
      setConfirmPassword('');
      setSuccess(result.message || 'Your password has been reset. Sign in with your new password.');
    } catch (err) {
      scrubTokenFromUrl();
      if (
        err instanceof ApiError &&
        err.status === 400 &&
        /invalid or has expired/i.test(err.detail)
      ) {
        setInvalid(true);
      } else {
        setError(errorMessage(err));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        <h1 className="serif auth-title">Reset password</h1>
        <p className="auth-lede muted">Choose a new password for your account.</p>

        {success ? (
          <div className="auth-form">
            <Notice>{success}</Notice>
            <p className="auth-lede muted">
              For your security, every signed-in device has been signed out. Sign in again with
              your new password.
            </p>
            <p className="auth-alt">
              <Link to={loginLink} className="lnk">
                Sign in with your new password
              </Link>
            </p>
          </div>
        ) : invalid ? (
          <div className="auth-form">
            <ErrorNote message={INVALID_LINK_MESSAGE} />
            <p className="auth-lede muted">
              Reset links are single-use and expire after a short time. Request a new link to
              continue.
            </p>
            <p className="auth-alt">
              <Link to={requestLink} className="lnk">
                Request a new reset link
              </Link>
              {' · '}
              <Link to={loginLink} className="lnk">
                Back to sign in
              </Link>
            </p>
          </div>
        ) : (
          <>
            <form className="form auth-form" onSubmit={handleSubmit} noValidate>
              <Field
                label="New password"
                htmlFor="reset-new-password"
                hint={PASSWORD_POLICY_HINT}
              >
                <PasswordInput
                  id="reset-new-password"
                  labelForToggle="new password"
                  autoComplete="new-password"
                  maxLength={20}
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                />
              </Field>
              <Field label="Confirm new password" htmlFor="reset-confirm-password">
                <PasswordInput
                  id="reset-confirm-password"
                  labelForToggle="confirm new password"
                  autoComplete="new-password"
                  maxLength={20}
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                />
              </Field>
              {error && <ErrorNote message={error} />}
              <button type="submit" className="btn auth-submit" disabled={busy}>
                {busy ? 'Resetting password…' : 'Reset password'}
              </button>
            </form>
            <p className="auth-alt">
              <Link to={requestLink} className="lnk">
                Request a new reset link
              </Link>
              {' · '}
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
