import { useEffect, useRef, useState, type ChangeEvent, type RefObject } from 'react';
import { api, errorMessage, type CsvImportIssue, type CsvImportResult, type ImportMode } from '../api';
import { IconDownload, IconUpload } from './icons';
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
    hint: 'Required columns: category, name. Money is integer paise; owner_allocations and details are JSON objects. owner_allocations is blank or {} for Unassigned, or a split of existing household members with positive whole-number percentages totaling 100. Each row adds a new active asset.',
  },
  {
    value: 'valuations',
    label: 'Asset valuations',
    hint: 'Required columns: asset_name, value_paise. asset_name must uniquely match an active asset in this household; source defaults to manual. Each row appends history, but backdated rows do not roll back a newer current value or valuation date. Business and investment-ledger assets are rejected.',
  },
  {
    value: 'loans',
    label: 'Loans',
    hint: 'Required columns: name, principal_paise. Rates are percentages (e.g. 10.5); collateral is a JSON object and owner must already exist. Each row adds a new loan with a generated schedule.',
  },
  {
    value: 'loan_payments',
    label: 'Loan payments',
    hint: 'Required columns: loan_name, amount_paise. loan_name must uniquely match an active loan; amount is positive, dates cannot be in the future, and rows for a loan must be non-decreasing by date within the file. principal_paise and interest_paise are optional pairs, is_prepayment uses true/false, prepayments cannot exceed outstanding principal or carry fees, and regular-loan recast mode is reduce_tenure (default) or reduce_emi. Payments update balances and prepayments recast schedules.',
  },
  {
    value: 'insurance',
    label: 'Insurance policies',
    hint: 'Required column: name. Categories: life, health, vehicle, other. Frequencies: monthly, quarterly, half_yearly, semi_annual, annual, yearly. due_rule is a JSON object and owner must already exist. Imported policies start active.',
  },
  {
    value: 'premiums',
    label: 'Insurance premiums',
    hint: 'Required columns: policy_name, amount_paise. policy_name must uniquely match an active policy; amount is positive, dates cannot be in the future, and rows for a policy must be non-decreasing by date within the file. Historical/backdated rows (before next due and today) append history without advancing next_due_on; current or overdue payments advance it.',
  },
  {
    value: 'income',
    label: 'Monthly income',
    hint: 'Required columns: month (YYYY-MM), take_home_paise. Owner must already exist or be blank for unassigned. Existing rows for the same month and owner are updated.',
  },
  {
    value: 'owners',
    label: 'Family members',
    hint: 'Required column: name; active is true or false (default true). Adds new family members; existing household names are rejected as duplicates, even when the existing owner is inactive.',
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

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  const mb = kb / 1024;
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

function focusInput(ref: RefObject<HTMLInputElement | null>) {
  window.requestAnimationFrame(() => ref.current?.focus());
}

type FileFieldProps = {
  id: string;
  label: string;
  accept: string;
  file: File | null;
  disabled: boolean;
  onChange: (event: ChangeEvent<HTMLInputElement>) => void;
  onClear?: () => void;
  inputRef?: RefObject<HTMLInputElement | null>;
};

function FileField({ id, label, accept, file, disabled, onChange, onClear, inputRef }: FileFieldProps) {
  const labelId = `${id}-label`;
  return (
    <div className="field">
      <span className="field-label" id={labelId}>
        {label}
      </span>
      <div
        className={`file-picker${file ? ' has-file' : ''}${disabled ? ' is-disabled' : ''}`}
      >
        <input
          id={id}
          ref={inputRef}
          className="sr-only"
          type="file"
          accept={accept}
          aria-labelledby={labelId}
          onChange={onChange}
          disabled={disabled}
        />
        <label htmlFor={id} className="btn-quiet btn-sm file-picker-trigger">
          <IconUpload size={15} />
          {file ? 'Change file' : 'Choose file'}
        </label>
        <span className="file-picker-meta">
          <span className={`file-picker-name${file ? '' : ' is-empty'}`} title={file?.name}>
            {file ? file.name : 'No file chosen'}
          </span>
          {file && (
            <>
              <span className="file-picker-size">{formatFileSize(file.size)}</span>
              {onClear && (
                <button
                  type="button"
                  className="lnk-btn file-picker-clear"
                  aria-label={`Remove ${label.toLowerCase()}`}
                  onClick={onClear}
                  disabled={disabled}
                >
                  Remove
                </button>
              )}
            </>
          )}
        </span>
      </div>
    </div>
  );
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
  const jsonFileInputRef = useRef<HTMLInputElement>(null);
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
    const next = event.target.files?.[0] ?? null;
    event.currentTarget.value = '';
    setFile(next);
    setConfirmText('');
    setError(null);
    setNotice(null);
  }

  function clearJsonFile() {
    setFile(null);
    setConfirmText('');
    setError(null);
    setNotice(null);
    if (jsonFileInputRef.current) jsonFileInputRef.current.value = '';
    focusInput(jsonFileInputRef);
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

  function clearCsvFile() {
    resetCsvSelection();
    setError(null);
    setNotice(null);
    focusInput(csvFileInputRef);
  }

  function handleCsvModuleChange(event: ChangeEvent<HTMLSelectElement>) {
    setImportModule(event.target.value as CsvImportModule);
    resetCsvSelection();
    setError(null);
    setNotice(null);
  }

  function handleCsvFileChange(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    event.currentTarget.value = '';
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
      focusInput(csvFileInputRef);
    } catch (err) {
      setError(errorMessage(err));
      setCsvPreview(null);
      focusInput(csvFileInputRef);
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
        Download a complete JSON backup or CSV files of your household ledger. Restore a JSON
        backup in merge or replace mode, or preview and import CSV rows for the eight supported
        ledger, history and family-member modules. Backup and format details are in
        <code>docs/IMPORT_EXPORT.md</code>; server-side database backup scripts are described in
        <code>docs/DEPLOYMENT.md</code>.
      </p>

      {notice && <Notice>{notice}</Notice>}
      {error && <ErrorNote message={error} />}

      <div className="transfer-grid">
        <div className="card transfer-card">
          <div className="card-head">
            <div>
              <h3 >Export</h3>
              <p className="card-sub">Backup or analyze your data</p>
            </div>
          </div>
          <p className="transfer-copy">
            A full JSON backup includes household settings, family members, custom views, assets
            with valuations, disposals and ledgers, loans with schedules and payments, insurance
            policies and premiums, income, monthly snapshots and activity history. Login
            credentials, sessions, agent tokens and instance-wide metal rates are never included.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn"
              onClick={() => void handleExportJson()}
              disabled={busy !== null}
            >
              {busy === 'json' ? (
                'Preparing backup…'
              ) : (
                <>
                  <IconDownload size={16} /> Download JSON backup
                </>
              )}
            </button>
          </div>

          <div className="transfer-divider" />

          <h4 className="form-subhead">CSV export</h4>
          <p className="hint transfer-hint">
            Flat UTF-8 CSV with paise amounts, ISO dates and JSON-encoded nested fields.
          </p>
          <div className="transfer-csv-row">
            <div className="field transfer-csv-label">
              <label className="field-label" htmlFor="csv-export-module">
                Module
              </label>
              <select
                id="csv-export-module"
                className="input"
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
            </div>
            <button
              type="button"
              className="btn-quiet"
              onClick={() => void handleExportCsv()}
              disabled={busy !== null}
            >
              {busy === 'csv' ? (
                'Preparing CSV…'
              ) : (
                <>
                  <IconDownload size={15} /> Download CSV
                </>
              )}
            </button>
          </div>
        </div>

        <div className="card transfer-card">
          <div className="card-head">
            <div>
              <h3 >Import</h3>
              <p className="card-sub">Restore from a JSON backup</p>
            </div>
          </div>

          <FileField
            id="import-file"
            inputRef={jsonFileInputRef}
            label="Backup file (.json)"
            accept=".json,application/json"
            file={file}
            disabled={busy !== null}
            onChange={handleFileChange}
            onClear={clearJsonFile}
          />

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
              <h3 >CSV import</h3>
              <p className="card-sub">Import assets, history, insurance policies, income or family members</p>
            </div>
          </div>
          <p className="transfer-copy">
            Choose the matching module, download its template and add one row per record. Amounts
            are integer paise, dates use <code>YYYY-MM-DD</code>, months use <code>YYYY-MM</code>,
            and nested fields are JSON objects. History rows match a unique active parent asset,
            loan or policy name in this household, with non-decreasing dates per parent and no
            future-dated payments or premiums. Owner fields on assets, loans, policies and income
            must reference an existing family member. Each import is all-or-nothing, and previews
            never change saved data.
          </p>

          <div className="csv-import-grid">
            <div className="csv-import-step">
              <h4 className="transfer-step-title">1. Choose a module and template</h4>
              <div className="transfer-csv-row">
                <div className="field transfer-csv-label">
                  <label className="field-label" htmlFor="csv-import-module">
                    Module
                  </label>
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
                </div>
                <button
                  type="button"
                  className="btn-quiet transfer-template-button"
                  onClick={() => void handleCsvTemplate()}
                  disabled={busy !== null}
                >
                  {busy === 'template' ? (
                    'Preparing template…'
                  ) : (
                    <>
                      <IconDownload size={15} /> Download template
                    </>
                  )}
                </button>
              </div>
              {moduleHint && <p className="hint transfer-hint">{moduleHint}</p>}
            </div>

            <div className="csv-import-step">
              <h4 className="transfer-step-title">2. Upload and preview</h4>
              <FileField
                id="csv-import-file"
                inputRef={csvFileInputRef}
                label="CSV file (.csv)"
                accept=".csv,text/csv"
                file={csvFile}
                disabled={busy !== null}
                onChange={handleCsvFileChange}
                onClear={clearCsvFile}
              />
              <div className="form-actions transfer-import-actions">
                <button
                  type="button"
                  className="btn-quiet"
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
            </div>
          </div>

          <div className="csv-preview-region" aria-live="polite" aria-atomic="false">
            {csvPreview && (
              <div className={`csv-preview ${csvPreview.valid ? 'is-valid' : 'is-invalid'}`}>
                <div className="csv-preview-head">
                  <h4 ref={csvPreviewHeadingRef} tabIndex={-1} className="csv-preview-title">
                    {csvPreview.valid ? 'Ready to import' : 'Fix these issues first'}
                  </h4>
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
                    <h5>Warnings ({csvPreview.warnings.length})</h5>
                    <ul>
                      {warningItems.map((issue, index) => (
                        <li key={`${issue.row}-${issue.column}-${index}`}>
                          {formatIssue(issue)}
                        </li>
                      ))}
                      {csvPreview.warnings.length > warningItems.length && (
                        <li>…and {csvPreview.warnings.length - warningItems.length} more</li>
                      )}
                    </ul>
                  </div>
                )}

                {csvPreview.errors.length > 0 && (
                  <div className="csv-issues csv-issues-error">
                    <h5>Row errors ({csvPreview.errors.length})</h5>
                    <ul>
                      {errorItems.map((issue, index) => (
                        <li key={`${issue.row}-${issue.column}-${index}`}>
                          {formatIssue(issue)}
                        </li>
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
