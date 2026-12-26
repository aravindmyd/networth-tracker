import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api, errorMessage, type OAuthConsentDetails } from '../api';
import { ErrorNote } from '../components/ui';

export default function OAuthConsentPage() {
  const location = useLocation();
  const [details, setDetails] = useState<OAuthConsentDetails | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<'approve' | 'deny' | null>(null);
  const queryKey = location.search;

  useEffect(() => {
    let cancelled = false;
    setDetails(null);
    setError(null);
    setLoading(true);
    api
      .oauthConsent(new URLSearchParams(queryKey))
      .then((result) => {
        if (!cancelled) setDetails(result);
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [queryKey]);

  async function decide(decision: 'approve' | 'deny') {
    if (busy || !details) return;
    setBusy(decision);
    setError(null);
    try {
      const result = await api.decideOAuthConsent({
        response_type: details.response_type,
        client_id: details.client_id,
        redirect_uri: details.redirect_uri,
        scope: details.scopes.join(' '),
        state: details.state,
        code_challenge: details.code_challenge,
        code_challenge_method: details.code_challenge_method,
        resource: details.resource,
        decision,
      });
      window.location.assign(result.redirect_to);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(null);
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        {loading && (
          <p className="muted" role="status">
            Checking the authorization request…
          </p>
        )}
        {!loading && error && !details && (
          <>
            <h1 className="serif auth-title">Authorization request</h1>
            <ErrorNote message={error} />
          </>
        )}
        {details && (
          <>
            <h1 className="serif auth-title">Authorize {details.client_name}?</h1>
            <p className="auth-lede muted">
              Signed in as {details.user.email}. Approving gives this agent scoped access to your
              household ledger.
            </p>
            <dl className="kv settings-kv">
              <div className="kv-row">
                <dt className="muted">Client</dt>
                <dd>{details.client_name}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Returns to</dt>
                <dd className="break">{details.redirect_uri}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Resource</dt>
                <dd className="break">{details.resource}</dd>
              </div>
            </dl>
            <dl
              className="kv settings-kv agent-consent-scopes"
              style={{ marginTop: '1rem' }}
            >
              {details.scope_details.map((scope) => (
                <div key={scope.scope} className="kv-row">
                  <dt>{scope.label}</dt>
                  <dd className="muted">
                    {scope.description} <span className="tag">{scope.scope}</span>
                  </dd>
                </div>
              ))}
            </dl>
            {error && <ErrorNote message={error} />}
            <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1.25rem' }}>
              <button
                type="button"
                className="btn"
                onClick={() => decide('approve')}
                disabled={busy !== null}
              >
                {busy === 'approve' ? 'Authorizing…' : 'Approve'}
              </button>
              <button
                type="button"
                className="btn-quiet"
                onClick={() => decide('deny')}
                disabled={busy !== null}
              >
                {busy === 'deny' ? 'Denying…' : 'Deny'}
              </button>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
