import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api, errorMessage } from '../api';
import type { TotpSetupOut, TotpStatusOut } from '../generated/api';
import { ConfirmPanel } from './ConfirmPanel';
import { ErrorNote, Field, Notice } from './ui';

export function TwoFactorSection() {
  const [status, setStatus] = useState<TotpStatusOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [setup, setSetup] = useState<TotpSetupOut | null>(null);
  const [code, setCode] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [showDisable, setShowDisable] = useState(false);
  const [disableCode, setDisableCode] = useState('');
  const [regenCode, setRegenCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api.getTwoFactorStatus());
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  async function handleStartSetup() {
    setBusy(true);
    setError(null);
    setNotice(null);
    setRecoveryCodes(null);
    try {
      setSetup(await api.setupTwoFactor());
      setCode('');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!code.trim()) {
      setError('Enter the 6-digit code from your authenticator app.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.confirmTwoFactor(code.trim());
      setRecoveryCodes(result.recovery_codes);
      setSetup(null);
      setCode('');
      setNotice('Two-factor authentication is enabled. Save your recovery codes now.');
      await loadStatus();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleRegenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!regenCode.trim()) {
      setError('Enter your current 6-digit authenticator code.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.regenerateRecoveryCodes(regenCode.trim());
      setRecoveryCodes(result.recovery_codes);
      setRegenCode('');
      setNotice('New recovery codes generated. Previous codes no longer work.');
      await loadStatus();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDisable() {
    if (!disableCode.trim()) {
      setError('Enter an authenticator or recovery code to disable 2FA.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.disableTwoFactor(disableCode.trim());
      setShowDisable(false);
      setDisableCode('');
      setRecoveryCodes(null);
      setNotice('Two-factor authentication disabled.');
      await loadStatus();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ marginTop: 'var(--space-6)', paddingTop: 'var(--space-5)', borderTop: '1px solid var(--border)' }}>
      <h3 className="serif form-subhead">Two-factor authentication (2FA)</h3>
      <p className="section-intro muted">
        Protect your sign-in with an authenticator app (TOTP) and single-use recovery codes.
      </p>
      {error && <ErrorNote message={error} />}
      {notice && <Notice>{notice}</Notice>}

      {loading ? (
        <p className="muted">Checking 2FA status…</p>
      ) : !status?.enabled ? (
        setup ? (
          <form className="form settings-form" onSubmit={handleConfirm} noValidate>
            <p className="muted">
              Add this setup key to your authenticator app (manual entry):
            </p>
            <p>
              <code className="fig" style={{ wordBreak: 'break-all' }}>
                {setup.secret}
              </code>
            </p>
            <p className="muted">
              <a href={setup.otpauth_uri} className="lnk">
                Open in authenticator app
              </a>
            </p>
            <Field label="Verification code" htmlFor="totp-confirm-code">
              <input
                id="totp-confirm-code"
                className="input"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={12}
                value={code}
                onChange={(event) => setCode(event.target.value)}
                placeholder="123456"
              />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn" disabled={busy}>
                {busy ? 'Enabling…' : 'Confirm & enable'}
              </button>
              <button
                type="button"
                className="btn-quiet"
                disabled={busy}
                onClick={() => {
                  setSetup(null);
                  setCode('');
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        ) : (
          <div className="form-actions">
            <button type="button" className="btn-outline" disabled={busy} onClick={() => void handleStartSetup()}>
              Set up 2FA
            </button>
          </div>
        )
      ) : (
        <>
          <p>
            <span className="status-pill status-active">Enabled</span>{' '}
            <span className="muted">
              {status.recovery_codes_remaining} recovery{' '}
              {status.recovery_codes_remaining === 1 ? 'code' : 'codes'} remaining
            </span>
          </p>

          {recoveryCodes && (
            <div className="card" style={{ padding: 'var(--space-4)', marginTop: 'var(--space-3)' }}>
              <p className="strong" style={{ marginTop: 0 }}>
                Save these recovery codes now
              </p>
              <p className="muted">Each code can be used once and will not be shown again.</p>
              <ul style={{ columns: 2, listStyle: 'none', padding: 0, margin: 0 }}>
                {recoveryCodes.map((rc) => (
                  <li key={rc} className="fig" style={{ padding: '2px 0' }}>
                    {rc}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <form className="form settings-form" onSubmit={handleRegenerate} noValidate>
            <Field label="Regenerate recovery codes" htmlFor="totp-regen-code" hint="Requires a current 6-digit code.">
              <input
                id="totp-regen-code"
                className="input"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={12}
                value={regenCode}
                onChange={(event) => setRegenCode(event.target.value)}
                placeholder="123456"
              />
            </Field>
            <div className="form-actions">
              <button type="submit" className="btn-quiet" disabled={busy}>
                Regenerate codes
              </button>
              <button
                type="button"
                className="btn-outline danger"
                disabled={busy}
                onClick={() => setShowDisable((v) => !v)}
              >
                Disable 2FA
              </button>
            </div>
          </form>

          {showDisable && (
            <ConfirmPanel
              title="Disable two-factor authentication?"
              headingLevel={3}
              busy={busy}
              onCancel={() => {
                setShowDisable(false);
                setDisableCode('');
              }}
            >
              <p className="muted">
                Enter an authenticator or recovery code to turn off two-factor authentication.
              </p>
              <Field label="Authenticator or recovery code" htmlFor="totp-disable-code">
                <input
                  id="totp-disable-code"
                  className="input"
                  type="text"
                  autoComplete="one-time-code"
                  maxLength={32}
                  value={disableCode}
                  onChange={(event) => setDisableCode(event.target.value)}
                  placeholder="123456 or XXXX-XXXX"
                />
              </Field>
              <div className="form-actions">
                <button
                  type="button"
                  className="btn-outline danger"
                  disabled={busy}
                  onClick={() => void handleDisable()}
                >
                  {busy ? 'Disabling…' : 'Disable 2FA'}
                </button>
                <button
                  type="button"
                  className="btn-quiet"
                  disabled={busy}
                  onClick={() => {
                    setShowDisable(false);
                    setDisableCode('');
                  }}
                >
                  Cancel
                </button>
              </div>
            </ConfirmPanel>
          )}
        </>
      )}
    </div>
  );
}
