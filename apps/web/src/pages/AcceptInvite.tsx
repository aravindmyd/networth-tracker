import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ErrorNote, Field, Notice } from '../components/ui';
import {
  inviteTokenFromLocation,
  stripInviteToken,
  validateAcceptInviteForm,
} from '../invite';


const INVALID_LINK_MESSAGE = 'This invite link is invalid or has expired.';

export default function AcceptInvitePage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, acceptInvite } = useAuth();
  // Prefer the URL-fragment token (never sent to the server/proxy logs); fall back to a
  // legacy query token for pre-fix links, and scrub both from the address bar/history.
  const [token] = useState(() => inviteTokenFromLocation(location.hash, location.search));
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [invalid, setInvalid] = useState(!token);
  const [busy, setBusy] = useState(false);

  function scrubTokenFromUrl() {
    if (typeof window === 'undefined') return;
    if (!window.location.search && !window.location.hash) return;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    const cleaned = stripInviteToken(window.location.href);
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
    const validation = validateAcceptInviteForm({ name, password, confirmPassword });
    if (validation) {
      setError(validation);
      return;
    }
    setBusy(true);
    try {
      await acceptInvite({ token, name: name.trim(), password });
      navigate('/', { replace: true });
    } catch (err) {
      scrubTokenFromUrl();
      if (
        err instanceof ApiError &&
        err.status === 400 &&
        /invalid or has expired/i.test(err.detail)
      ) {
        setInvalid(true);
      } else if (err instanceof ApiError && err.status === 409) {
        setError(`${err.detail} Sign in with your existing account or ask a household admin for a new invite.`);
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
        <h1 className="serif auth-title">Accept invitation</h1>
        <p className="auth-lede muted">
          Create your account to join the household ledger. You will be signed in automatically
          with {user ? 'a new separate session' : 'your new login'}.
        </p>

        {invalid ? (
          <div className="auth-form">
            <ErrorNote message={INVALID_LINK_MESSAGE} />
            <p className="auth-lede muted">
              Invite links are single-use and expire after a few days. Ask a household admin to
              send a new invite if you still need access.
            </p>
            <p className="auth-alt">
              <Link to="/login" className="lnk">
                Back to sign in
              </Link>
            </p>
          </div>
        ) : (
          <>
            <form className="form auth-form" onSubmit={handleSubmit} noValidate>
              <Field label="Your name" htmlFor="accept-name">
                <input
                  id="accept-name"
                  className="input"
                  type="text"
                  autoComplete="name"
                  maxLength={120}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="e.g. Priya"
                />
              </Field>
              <Field
                label="Password"
                htmlFor="accept-password"
                hint="8–20 characters. Avoid your name, email, or common passwords."
              >
                <input
                  id="accept-password"
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  maxLength={20}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </Field>
              <Field label="Confirm password" htmlFor="accept-confirm-password">
                <input
                  id="accept-confirm-password"
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  maxLength={20}
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                />
              </Field>
              {error && <ErrorNote message={error} />}
              <button type="submit" className="btn auth-submit" disabled={busy}>
                {busy ? 'Creating account…' : 'Create account'}
              </button>
            </form>
            <Notice>
              Already have an account?{' '}
              <Link to="/login" className="lnk">
                Sign in
              </Link>
            </Notice>
          </>
        )}
      </div>
    </main>
  );
}
