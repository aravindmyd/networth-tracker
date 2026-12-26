import { useEffect, useState, type ChangeEvent } from 'react';
import { api, errorMessage, type ImportMode } from '../api';
import { ErrorNote, Notice } from './ui';

const CSV_MODULES: { value: string; label: string }[] = [
  { value: 'assets', label: 'Assets' },
  { value: 'valuations', label: 'Asset valuations' },
  { value: 'loans', label: 'Loans' },
  { value: 'loan_payments', label: 'Loan payments' },
  { value: 'insurance', label: 'Insurance policies' },
  { value: 'premiums', label: 'Insurance premiums' },
  { value: 'income', label: 'Monthly income' },
  { value: 'business_transactions', label: 'Business transactions' },
  { value: 'investment_transactions', label: 'Investment transactions' },
  { value: 'snapshots', label: 'Monthly snapshots' },
  { value: 'owners', label: 'Family members' },
  { value: 'custom_views', label: 'Custom views' },
];

const IMPORT_NOTICE_KEY = 'wt.importNotice';

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Revoke after the browser has had a chance to start the download.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatSkipped(skipped: Record<string, number>): string {
  const parts = Object.entries(skipped)
    .filter(([, count]) => count > 0)
    .map(([key, count]) => `${key.replace(/_/g, ' ')}: ${count}`);
  return parts.length > 0 ? ` Skipped — ${parts.join(', ')}.` : '';
}

export function ImportExportSection() {
  const [busy, setBusy] = useState<'json' | 'csv' | 'import' | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [csvModule, setCsvModule] = useState('assets');
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<ImportMode>('merge');
  const [confirmText, setConfirmText] = useState('');

  useEffect(() => {
    try {
      const flash = window.sessionStorage.getItem(IMPORT_NOTICE_KEY);
      if (flash) {
        window.sessionStorage.removeItem(IMPORT_NOTICE_KEY);
        setNotice(flash);
      }
    } catch {
      // Session storage can be unavailable in private contexts; ignore the flash message.
    }
  }, []);

  async function handleExportJson() {
    if (busy) return;
    setBusy('json');
    setError(null);
    setNotice(null);
    try {
      const { blob, filename } = await api.exportJson();
      saveBlob(blob, filename);
      setNotice('JSON backup downloaded.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleExportCsv() {
    if (busy) return;
    setBusy('csv');
    setError(null);
    setNotice(null);
    try {
      const { blob, filename } = await api.exportCsv(csvModule);
      saveBlob(blob, filename);
      setNotice('CSV export downloaded.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] ?? null);
    setConfirmText('');
    setError(null);
    setNotice(null);
  }

  function selectMode(next: ImportMode) {
    setMode(next);
    setConfirmText('');
    setError(null);
    setNotice(null);
  }

  const canImport =
    file !== null && busy === null && (mode === 'merge' || confirmText.trim().toLowerCase() === 'replace');

  async function handleImport() {
    if (!file || busy) return;
    if (mode === 'replace' && confirmText.trim().toLowerCase() !== 'replace') {
      setError("Type 'replace' to confirm replacing the current household ledger.");
      return;
    }
    setBusy('import');
    setError(null);
    setNotice(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(await file.text());
    } catch {
      setError('That file is not valid JSON. Choose a Wealth Tracker JSON backup.');
      setBusy(null);
      return;
    }
    try {
      const result = await api.importData(
        parsed,
        mode,
        mode === 'replace' ? 'replace' : undefined,
      );
      const flash = `${result.message}${formatSkipped(result.skipped)}`;
      try {
        window.sessionStorage.setItem(IMPORT_NOTICE_KEY, flash);
      } catch {
        // Reload still refreshes the page even if the flash cannot be persisted.
      }
      window.location.reload();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(null);
    }
  }

  return (
    <section className="section" id="import-export">
      <h2 className="serif">Import &amp; export</h2>
      <p className="section-intro muted">
        Download a complete JSON backup of your household ledger or CSV exports for
        spreadsheets. Import a JSON backup in merge (additive) or replace (full restore) mode.
        Server-side database backup and restore scripts are described in{' '}
        <code>docs/DEPLOYMENT.md</code>; backup file details are in{' '}
        <code>docs/IMPORT_EXPORT.md</code>.
      </p>

      {notice && <Notice>{notice}</Notice>}
      {error && <ErrorNote message={error} />}

      <div className="transfer-grid">
        <div className="card transfer-card">
          <div className="card-head">
            <div>
              <h2>Export</h2>
              <p className="card-sub">Backup or analyze your data</p>
            </div>
          </div>
          <p className="transfer-copy">
            A full JSON backup includes household settings, family members, custom views,
            assets with valuations/disposals/ledgers, loans with schedules/payments, insurance
            policies with premiums, income, monthly snapshots and activity history. Login
            credentials, sessions, agent tokens and instance-wide metal rates are never
            included.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void handleExportJson()}
              disabled={busy !== null}
            >
              {busy === 'json' ? 'Preparing backup…' : 'Download JSON backup'}
            </button>
          </div>

          <div className="transfer-divider" />

          <h3 className="form-subhead">CSV export</h3>
          <p className="hint transfer-hint">
            Flat UTF-8 CSV with paise amounts, ISO dates and JSON-encoded nested fields.
          </p>
          <div className="transfer-csv-row">
            <label className="transfer-csv-label">
              <span className="sr-only">CSV module</span>
              <select
                className="input"
                aria-label="CSV export module"
                value={csvModule}
                onChange={(event) => setCsvModule(event.target.value)}
                disabled={busy !== null}
              >
                {CSV_MODULES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => void handleExportCsv()}
              disabled={busy !== null}
            >
              {busy === 'csv' ? 'Preparing CSV…' : 'Download CSV'}
            </button>
          </div>
        </div>

        <div className="card transfer-card">
          <div className="card-head">
            <div>
              <h2>Import</h2>
              <p className="card-sub">Restore from a JSON backup</p>
            </div>
          </div>

          <div className="field">
            <label className="field-label" htmlFor="import-file">
              Backup file (.json)
            </label>
            <input
              id="import-file"
              className="input transfer-file"
              type="file"
              accept=".json,application/json"
              onChange={handleFileChange}
              disabled={busy !== null}
            />
            {file && (
              <p className="hint">
                {file.name} · {Math.max(1, Math.round(file.size / 1024))} KB
              </p>
            )}
          </div>

          <fieldset className="transfer-modes">
            <legend className="field-label">Import mode</legend>
            <label className="transfer-radio">
              <input
                type="radio"
                name="import-mode"
                value="merge"
                checked={mode === 'merge'}
                onChange={() => selectMode('merge')}
                disabled={busy !== null}
              />
              <span>
                <strong>Merge</strong>
                <small>
                  Preserves existing data. Reuses/creates family members, skips duplicate custom
                  views, updates income and unlocked snapshots, and adds assets, loans and
                  policies as new records.
                </small>
              </span>
            </label>
            <label className="transfer-radio">
              <input
                type="radio"
                name="import-mode"
                value="replace"
                checked={mode === 'replace'}
                onChange={() => selectMode('replace')}
                disabled={busy !== null}
              />
              <span>
                <strong>Replace</strong>
                <small>
                  Deletes the current household ledger (assets, loans, insurance, income,
                  snapshots, views, family members and activity) and restores the backup.
                  Login accounts and sessions stay.
                </small>
              </span>
            </label>
          </fieldset>

          {mode === 'replace' && (
            <div className="field transfer-confirm">
              <label className="field-label" htmlFor="import-confirm">
                Type <code>replace</code> to confirm
              </label>
              <input
                id="import-confirm"
                className="input"
                type="text"
                value={confirmText}
                onChange={(event) => setConfirmText(event.target.value)}
                placeholder="replace"
                autoComplete="off"
                disabled={busy !== null}
              />
            </div>
          )}

          <div className="form-actions transfer-import-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void handleImport()}
              disabled={!canImport}
            >
              {busy === 'import' ? 'Importing…' : 'Import backup'}
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
