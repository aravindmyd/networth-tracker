import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { api, errorMessage, type CsvImportIssue, type CsvImportResult, type ImportMode } from '../api';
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

const CSV_IMPORT_MODULES = [
  {
    value: 'assets',
    label: 'Assets',
    hint: 'Required columns: category, name. Money is integer paise; owner_allocations and details are JSON objects. Each row adds a new active asset.',
  },
  {
    value: 'loans',
    label: 'Loans',
    hint: 'Required columns: name, principal_paise. Rates are percentages (e.g. 10.5); collateral is a JSON object. Each row adds a new loan with a generated schedule.',
  },
  {
    value: 'insurance',
    label: 'Insurance policies',
    hint: 'Required column: name. Categories: life, health, vehicle, other. Frequencies: monthly, quarterly, half_yearly, semi_annual, annual, yearly. due_rule is a JSON object.',
  },
  {
    value: 'income',
    label: 'Monthly income',
    hint: 'Required columns: month (YYYY-MM), take_home_paise. Existing rows for the same month and owner are updated.',
  },
] as const;

type CsvImportModule = (typeof CSV_IMPORT_MODULES)[number]['value'];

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

function formatIssue(issue: CsvImportIssue): string {
  const location = [issue.row !== null ? `Row ${issue.row}` : null, issue.column]
    .filter(Boolean)
    .join(' · ');
  return location ? `${location}: ${issue.message}` : issue.message;
}

function countLabel(key: string): string {
  return key.replace(/_/g, ' ');
}

export function ImportExportSection() {
  const [busy, setBusy] = useState<
    'json' | 'csv' | 'import' | 'template' | 'csv-preview' | 'csv-commit' | null
  >(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [csvModule, setCsvModule] = useState('assets');
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<ImportMode>('merge');
  const [confirmText, setConfirmText] = useState('');
  const [importModule, setImportModule] = useState<CsvImportModule>('assets');
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvPreview, setCsvPreview] = useState<CsvImportResult | null>(null);
  const csvFileInputRef = useRef<HTMLInputElement>(null);
  const csvPreviewHeadingRef = useRef<HTMLHeadingElement>(null);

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

  useEffect(() => {
    if (csvPreview) csvPreviewHeadingRef.current?.focus();
  }, [csvPreview]);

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

  function resetCsvSelection() {
    setCsvFile(null);
    setCsvPreview(null);
    if (csvFileInputRef.current) csvFileInputRef.current.value = '';
  }

  function handleCsvModuleChange(event: ChangeEvent<HTMLSelectElement>) {
    setImportModule(event.target.value as CsvImportModule);
    resetCsvSelection();
    setError(null);
    setNotice(null);
  }

  function handleCsvFileChange(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    setCsvFile(next);
    setCsvPreview(null);
    setError(null);
    setNotice(null);
    if (next && !next.name.toLowerCase().endsWith('.csv')) {
      setError('Choose a .csv file exported from the template.');
    }
  }

  async function handleCsvTemplate() {
    if (busy) return;
    setBusy('template');
    setError(null);
    setNotice(null);
    try {
      const { blob, filename } = await api.importCsvTemplate(importModule);
      saveBlob(blob, filename);
      const label = CSV_IMPORT_MODULES.find((option) => option.value === importModule)?.label;
      setNotice(`${label ?? importModule} CSV template downloaded.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleCsvPreview() {
    if (!csvFile || busy) return;
    if (!csvFile.name.toLowerCase().endsWith('.csv')) {
      setError('Choose a .csv file exported from the template.');
      return;
    }
    setBusy('csv-preview');
    setError(null);
    setNotice(null);
    setCsvPreview(null);
    try {
      // Send the File/Blob bytes as-is so the server validates UTF-8 strictly.
      const result = await api.importCsv(importModule, csvFile, true);
      setCsvPreview(result);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function handleCsvImport() {
    if (!csvFile || !csvPreview?.valid || busy) return;
    setBusy('csv-commit');
    setError(null);
    setNotice(null);
    try {
      const result = await api.importCsv(importModule, csvFile, false);
      setNotice(result.message);
      resetCsvSelection();
    } catch (err) {
      setError(errorMessage(err));
      setCsvPreview(null);
    } finally {
      setBusy(null);
    }
  }

  const moduleHint = CSV_IMPORT_MODULES.find((option) => option.value === importModule)?.hint;
  const csvFileIsCsv = csvFile !== null && csvFile.name.toLowerCase().endsWith('.csv');
  const canPreviewCsv = csvFileIsCsv && busy === null;
  const warningItems = csvPreview?.warnings.slice(0, 20) ?? [];
  const errorItems = csvPreview?.errors.slice(0, 50) ?? [];

  return (
    <section className="section" id="import-export">
      <h2 className="serif">Import &amp; export</h2>
      <p className="section-intro muted">
        Download a complete JSON backup of your household ledger or CSV exports for
        spreadsheets. Import a JSON backup in merge (additive) or replace (full restore) mode,
        or preview and import CSV files for main modules. Server-side database backup and
        restore scripts are described in <code>docs/DEPLOYMENT.md</code>; backup and CSV
        format details are in <code>docs/IMPORT_EXPORT.md</code>.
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

        <div className="card transfer-card transfer-card-wide">
          <div className="card-head">
            <div>
              <h2>CSV import</h2>
              <p className="card-sub">Download a template, preview validation, then import</p>
            </div>
          </div>
          <p className="transfer-copy">
            Supported modules: assets, loans, insurance policies and monthly income. Download
            the template, add one row per record, and preview the file before importing.
            Amounts are integer paise, dates are ISO <code>YYYY-MM-DD</code>, months are{' '}
            <code>YYYY-MM</code>, and nested fields are JSON objects. Family members named in
            owners or allocations must already exist in the household. Each import is
            all-or-nothing, and a preview never changes saved data.
          </p>

          <div className="transfer-csv-row">
            <label className="transfer-csv-label" htmlFor="csv-import-module">
              <span className="field-label">Module</span>
              <select
                id="csv-import-module"
                className="input"
                value={importModule}
                onChange={handleCsvModuleChange}
                disabled={busy !== null}
              >
                {CSV_IMPORT_MODULES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="btn-quiet transfer-template-button"
              onClick={() => void handleCsvTemplate()}
              disabled={busy !== null}
            >
              {busy === 'template' ? 'Preparing template…' : 'Download template'}
            </button>
          </div>
          {moduleHint && <p className="hint transfer-hint">{moduleHint}</p>}

          <div className="field">
            <label className="field-label" htmlFor="csv-import-file">
              CSV file (.csv)
            </label>
            <input
              id="csv-import-file"
              ref={csvFileInputRef}
              className="input transfer-file"
              type="file"
              accept=".csv,text/csv"
              onChange={handleCsvFileChange}
              disabled={busy !== null}
            />
            {csvFile && (
              <p className="hint">
                {csvFile.name} · {Math.max(1, Math.round(csvFile.size / 1024))} KB
              </p>
            )}
          </div>

          <div className="form-actions transfer-import-actions">
            <button
              type="button"
              className={csvPreview?.valid ? 'btn-quiet' : 'btn'}
              onClick={() => void handleCsvPreview()}
              disabled={!canPreviewCsv}
            >
              {busy === 'csv-preview' ? 'Validating…' : 'Preview CSV'}
            </button>
            {csvPreview &&
              (csvPreview.valid ? (
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleCsvImport()}
                  disabled={busy !== null}
                >
                  {busy === 'csv-commit'
                    ? 'Importing…'
                    : `Import ${csvPreview.valid_rows} row${csvPreview.valid_rows === 1 ? '' : 's'}`}
                </button>
              ) : (
                <button type="button" className="btn" disabled>
                  Fix errors to import
                </button>
              ))}
          </div>

          <div className="csv-preview-region" aria-live="polite" aria-atomic="false">
            {csvPreview && (
              <div
                className={`csv-preview ${csvPreview.valid ? 'is-valid' : 'is-invalid'}`}
              >
                <div className="csv-preview-head">
                  <h3
                    ref={csvPreviewHeadingRef}
                    tabIndex={-1}
                    className="csv-preview-title"
                  >
                    {csvPreview.valid ? 'Ready to import' : 'Fix these issues first'}
                  </h3>
                  <span>{csvPreview.message}</span>
                </div>
              <dl className="csv-preview-stats">
                <div>
                  <dt>Rows</dt>
                  <dd className="fig">{csvPreview.total_rows}</dd>
                </div>
                <div>
                  <dt>Valid</dt>
                  <dd className="fig">{csvPreview.valid_rows}</dd>
                </div>
                <div>
                  <dt>Errors</dt>
                  <dd className="fig">{csvPreview.errors.length}</dd>
                </div>
                {Object.entries(csvPreview.counts).map(([key, value]) => (
                  <div key={key}>
                    <dt>{countLabel(key)}</dt>
                    <dd className="fig">{value}</dd>
                  </div>
                ))}
              </dl>

              {csvPreview.warnings.length > 0 && (
                <div className="csv-issues csv-issues-warning">
                  <h4>Warnings ({csvPreview.warnings.length})</h4>
                  <ul>
                    {warningItems.map((issue, index) => (
                      <li key={`${issue.row}-${issue.column}-${index}`}>{formatIssue(issue)}</li>
                    ))}
                    {csvPreview.warnings.length > warningItems.length && (
                      <li>…and {csvPreview.warnings.length - warningItems.length} more</li>
                    )}
                  </ul>
                </div>
              )}

              {csvPreview.errors.length > 0 && (
                <div className="csv-issues csv-issues-error">
                  <h4>Row errors ({csvPreview.errors.length})</h4>
                  <ul>
                    {errorItems.map((issue, index) => (
                      <li key={`${issue.row}-${issue.column}-${index}`}>{formatIssue(issue)}</li>
                    ))}
                    {csvPreview.errors.length > errorItems.length && (
                      <li>…and {csvPreview.errors.length - errorItems.length} more</li>
                    )}
                  </ul>
                </div>
              )}
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
