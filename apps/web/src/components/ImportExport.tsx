import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type RefObject,
} from 'react';
import {
  api,
  errorMessage,
  type CsvImportIssue,
  type CsvImportResult,
  type FullBackupConfig,
  type ImportMode,
} from '../api';
import { useAuth } from '../auth';
import {
  DEFAULT_FULL_BACKUP_LIMITS,
  FULL_RESTORE_CONFIRMATION,
  fullBackupLimitsSummary,
  orphanUploadWarning,
  parseFullBackupDownloadError,
  validateFullRestoreForm,
  type FullRestoreField,
} from '../fullBackup';
import { TRANSFER_TABS, backupChoiceById, type TransferTabId } from '../backupOptions';
import { IconCheck, IconDownload, IconUpload } from './icons';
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
  {
    value: 'credit_cards',
    label: 'Credit cards',
    hint: 'Required columns: name, due_day (1-31). Optional: issuer, last4 (4 digits), owner (must already exist), credit_limit_paise, statement_day, annual_fee_paise, fee_waiver_spend_paise, fee_renewal_month (1-12), notes, status (active or closed). Each row adds a new card; names must be unique within the household.',
  },
  {
    value: 'credit_card_bills',
    label: 'Credit card bills',
    hint: 'Required columns: card_name, billing_month (YYYY-MM), statement_amount_paise. card_name must match an existing card. Optional: statement_date, due_date (defaults from the card due day), paid_amount_paise (default 0), paid_on, paid_via_app, note. Each card can have one bill per month; bills already recorded are not changed by import.',
  },
] as const;

type CsvImportModule = (typeof CSV_IMPORT_MODULES)[number]['value'];

const CSV_COLUMNS: Record<CsvImportModule, string[]> = {
  assets: ['category', 'name', 'owner_allocations', 'acquired_on', 'invested_paise', 'current_value_paise', 'monthly_investment_paise', 'units', 'nav_paise', 'valuation_on', 'notes', 'details'],
  valuations: ['asset_name', 'on', 'value_paise', 'source', 'note'],
  loans: ['type', 'name', 'lender', 'owner', 'principal_paise', 'annual_rate_pct', 'tenure_months', 'emi_paise', 'first_due_on', 'start_on', 'maturity_on', 'opening_paid_instalments', 'collateral'],
  loan_payments: ['loan_name', 'on', 'amount_paise', 'principal_paise', 'interest_paise', 'fees_paise', 'mode', 'note', 'is_prepayment'],
  insurance: ['category', 'name', 'owner', 'insurer', 'policy_no', 'covered', 'sum_insured_paise', 'premium_paise', 'frequency', 'due_rule', 'next_due_on'],
  premiums: ['policy_name', 'on', 'amount_paise', 'period_covered', 'note'],
  income: ['month', 'owner', 'take_home_paise'],
  owners: ['name', 'active'],
  credit_cards: ['name', 'issuer', 'last4', 'owner', 'credit_limit_paise', 'statement_day', 'due_day', 'annual_fee_paise', 'fee_waiver_spend_paise', 'fee_renewal_month', 'notes', 'status'],
  credit_card_bills: ['card_name', 'billing_month', 'statement_date', 'due_date', 'statement_amount_paise', 'paid_amount_paise', 'paid_on', 'paid_via_app', 'note'],
};

const CSV_REQUIRED_COLUMNS: Record<CsvImportModule, string[]> = {
  assets: ['category', 'name'], valuations: ['asset_name', 'value_paise'],
  loans: ['name', 'principal_paise'], loan_payments: ['loan_name', 'amount_paise'],
  insurance: ['name'], premiums: ['policy_name', 'amount_paise'],
  income: ['month', 'take_home_paise'], owners: ['name'],
  credit_cards: ['name', 'due_day'],
  credit_card_bills: ['card_name', 'billing_month', 'statement_amount_paise'],
};

function parseCsvHeader(text: string): string[] {
  const cells: string[] = [];
  let cell = '';
  let quoted = false;
  for (let index = text.charCodeAt(0) === 0xfeff ? 1 : 0; index < text.length; index += 1) {
    const char = text[index];
    if (quoted) {
      if (char === '"' && text[index + 1] === '"') { cell += '"'; index += 1; }
      else if (char === '"') quoted = false;
      else cell += char;
    } else if (char === '"' && cell.length === 0) quoted = true;
    else if (char === ',') { cells.push(cell); cell = ''; }
    else if (char === '\n' || char === '\r') {
      if (char === '\r' && text[index + 1] === '\n') index += 1;
      cells.push(cell);
      return cells;
    } else cell += char;
  }
  cells.push(cell);
  return cells;
}

const IMPORT_NOTICE_KEY = 'wt.importNotice';
const FULL_DOWNLOAD_FRAME_NAME = 'wt-full-backup-download';
const FULL_BACKUP_CHOICE = backupChoiceById('full');
const JSON_BACKUP_CHOICE = backupChoiceById('json');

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
  return parts.length > 0 ? ` Skipped: ${parts.join(', ')}.` : '';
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
  const { user } = useAuth();
  const isOwner = user?.role === 'owner';
  const [busy, setBusy] = useState<
    | 'json'
    | 'csv'
    | 'import'
    | 'template'
    | 'csv-preview'
    | 'csv-commit'
    | 'full-download'
    | 'full-restore'
    | null
  >(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [csvModule, setCsvModule] = useState('assets');
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<ImportMode>('merge');
  const [confirmText, setConfirmText] = useState('');
  const [importModule, setImportModule] = useState<CsvImportModule>('assets');
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvHeaders, setCsvHeaders] = useState<string[]>([]);
  const [columnMapping, setColumnMapping] = useState<Record<string, string>>({});
  const [csvPreview, setCsvPreview] = useState<CsvImportResult | null>(null);
  const [fullConfig, setFullConfig] = useState<FullBackupConfig>({
    ...DEFAULT_FULL_BACKUP_LIMITS,
    orphan_upload_files: 0,
  });
  const [fullFile, setFullFile] = useState<File | null>(null);
  const [fullConfirm, setFullConfirm] = useState('');
  const [fullPassword, setFullPassword] = useState('');
  const [fullFieldError, setFullFieldError] = useState<FullRestoreField | null>(null);
  const [restoreProgress, setRestoreProgress] = useState(0);
  const [transferTab, setTransferTab] = useState<TransferTabId>('backup');
  const transferTabRefs = useRef<Record<TransferTabId, HTMLButtonElement | null>>({
    backup: null,
    restore: null,
    csv: null,
  });
  const jsonFileInputRef = useRef<HTMLInputElement>(null);
  const csvFileInputRef = useRef<HTMLInputElement>(null);
  const csvPreviewHeadingRef = useRef<HTMLHeadingElement>(null);
  const fullFileInputRef = useRef<HTMLInputElement>(null);
  const fullConfirmRef = useRef<HTMLInputElement>(null);
  const fullPasswordRef = useRef<HTMLInputElement>(null);
  const fullDownloadFrameRef = useRef<HTMLIFrameElement>(null);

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

  function handleTransferTabKeyDown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    index: number,
  ) {
    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % TRANSFER_TABS.length;
    else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + TRANSFER_TABS.length) % TRANSFER_TABS.length;
    } else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = TRANSFER_TABS.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    const next = TRANSFER_TABS[nextIndex];
    setTransferTab(next.id);
    transferTabRefs.current[next.id]?.focus();
  }

  useEffect(() => {
    let cancelled = false;
    api
      .fullBackupConfig()
      .then((config) => {
        if (!cancelled) setFullConfig(config);
      })
      .catch(() => {
        // Fall back to the documented defaults if the config endpoint is unavailable.
      });
    return () => {
      cancelled = true;
    };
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

  async function handleFullBackupDownload() {
    if (busy || !isOwner) return;
    setBusy('full-download');
    setError(null);
    setNotice(null);
    try {
      const status = await api.fullBackupStatus();
      setFullConfig((previous) => ({
        ...previous,
        orphan_upload_files: status.orphan_upload_files,
      }));
      if (!status.ready) {
        setError(
          status.issues.length > 0
            ? status.issues.join(' ')
            : 'Full backup is not ready. Fix the reported issue and try again.',
        );
        return;
      }
      // Direct same-origin download into a hidden iframe: the browser streams the ZIP to
      // disk without JS Blob memory buffering and a post-preflight error response stays out
      // of the main page (the iframe onLoad handler surfaces its JSON/text detail as an alert).
      const frame = fullDownloadFrameRef.current;
      if (!frame) {
        setError('Full backup download is unavailable in this browser. Reload and try again.');
        return;
      }
      try {
        // Clear any previous iframe error document so a stale body can never re-surface.
        frame.contentDocument?.body?.replaceChildren();
      } catch {
        // Ignore inaccessible iframe documents; same-origin navigation handles errors.
      }
      // Navigate the off-screen (not display:none) iframe directly. Chromium cancels
      // downloads initiated from display:none frames; a unique cache-busting query makes
      // repeat clicks reload the endpoint while keeping the same path for auth/headers.
      const separator = api.fullBackupDownloadUrl().includes('?') ? '&' : '?';
      frame.src = `${api.fullBackupDownloadUrl()}${separator}_wt=${Date.now()}`;
      const warning = orphanUploadWarning(status.orphan_upload_files);
      setNotice(
        warning
          ? `Full backup download started. ${warning}`
          : 'Full backup download started; check your browser downloads.',
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  function handleFullDownloadFrameLoad() {
    const frame = fullDownloadFrameRef.current;
    if (!frame) return;
    let bodyText = '';
    try {
      bodyText = frame.contentDocument?.body?.textContent ?? '';
    } catch {
      return;
    }
    const message = parseFullBackupDownloadError(bodyText);
    if (!message) return;
    setBusy(null);
    setNotice(null);
    setError(message);
  }

  function handleFullFileChange(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    event.currentTarget.value = '';
    setFullFile(next);
    setFullConfirm('');
    setFullPassword('');
    setFullFieldError(null);
    setError(null);
    setNotice(null);
    if (next && !next.name.toLowerCase().endsWith('.zip')) {
      setError('Choose a full backup .zip file downloaded from Wealth Tracker.');
      setFullFieldError('file');
    }
  }

  function clearFullFile() {
    setFullFile(null);
    setFullConfirm('');
    setFullPassword('');
    setFullFieldError(null);
    setError(null);
    setNotice(null);
    if (fullFileInputRef.current) fullFileInputRef.current.value = '';
    focusInput(fullFileInputRef);
  }

  async function handleFullRestore() {
    if (!fullFile || busy || !isOwner) return;
    setError(null);
    setNotice(null);
    const issue = validateFullRestoreForm({
      fileName: fullFile.name,
      fileSize: fullFile.size,
      confirmation: fullConfirm,
      password: fullPassword,
      maxBytes: fullConfig.full_backup_max_bytes,
    });
    if (issue) {
      setError(issue.message);
      setFullFieldError(issue.field);
      if (issue.field === 'file') focusInput(fullFileInputRef);
      else if (issue.field === 'confirmation') fullConfirmRef.current?.focus();
      else fullPasswordRef.current?.focus();
      return;
    }
    setBusy('full-restore');
    setRestoreProgress(0);
    setFullFieldError(null);
    try {
      const result = await api.restoreFullBackup(
        fullFile,
        fullConfirm,
        fullPassword,
        setRestoreProgress,
      );
      try {
        window.sessionStorage.setItem(IMPORT_NOTICE_KEY, result.message);
      } catch {
        // Reload still refreshes the page even if the flash cannot be persisted.
      }
      setFullPassword('');
      window.location.reload();
    } catch (err) {
      setError(errorMessage(err));
      setFullPassword('');
      setBusy(null);
      setRestoreProgress(0);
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
    setCsvHeaders([]);
    setColumnMapping({});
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
    setCsvHeaders([]);
    setColumnMapping({});
    setError(null);
    setNotice(null);
    if (next && !next.name.toLowerCase().endsWith('.csv')) {
      setError('Choose a .csv file exported from the template.');
    } else if (next) {
      void next.text().then((text) => {
        const headers = parseCsvHeader(text);
        setCsvHeaders(headers);
        setColumnMapping(Object.fromEntries(
          CSV_COLUMNS[importModule]
            .filter((field) => headers.includes(field))
            .map((field) => [field, field]),
        ));
      }).catch(() => setError('Could not read the CSV header. Choose a UTF-8 CSV file.'));
    }
  }

  function setMappedColumn(field: string, source: string) {
    setColumnMapping((current) => ({ ...current, [field]: source }));
    setCsvPreview(null);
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
      const mapping = Object.fromEntries(Object.entries(columnMapping).filter(([, source]) => source));
      const result = await api.importCsv(importModule, csvFile, true, mapping);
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
      const mapping = Object.fromEntries(Object.entries(columnMapping).filter(([, source]) => source));
      const result = await api.importCsv(importModule, csvFile, false, mapping);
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

  const orphanWarning = orphanUploadWarning(fullConfig.orphan_upload_files);
  const moduleHint = CSV_IMPORT_MODULES.find((option) => option.value === importModule)?.hint;
  const csvFileIsCsv = csvFile !== null && csvFile.name.toLowerCase().endsWith('.csv');
  const canPreviewCsv = csvFileIsCsv && csvHeaders.length > 0 && busy === null;
  const warningItems = csvPreview?.warnings.slice(0, 20) ?? [];
  const errorItems = csvPreview?.errors.slice(0, 50) ?? [];

  return (
    <section className="section settings-transfer-section" id="import-export">
      <h2 className="serif" tabIndex={-1}>
        Import &amp; export
      </h2>
      <p className="section-intro muted">
        Back up this household, restore a backup, or move individual modules as CSV. Backups
        include household data only; login accounts, sessions and API tokens are never included.
      </p>

      {notice && <Notice>{notice}</Notice>}
      {error && <ErrorNote message={error} />}

      <div className="transfer-tabs" role="tablist" aria-label="Import and export sections">
        {TRANSFER_TABS.map((tab, index) => {
          const active = transferTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(node) => {
                transferTabRefs.current[tab.id] = node;
              }}
              type="button"
              role="tab"
              id={`transfer-tab-${tab.id}`}
              aria-selected={active}
              aria-controls={`transfer-panel-${tab.id}`}
              tabIndex={active ? 0 : -1}
              className={`transfer-tab${active ? ' is-active' : ''}`}
              onClick={() => setTransferTab(tab.id)}
              onKeyDown={(event) => handleTransferTabKeyDown(event, index)}
            >
              <span className="transfer-tab-label">{tab.label}</span>
              <span className="transfer-tab-hint">{tab.hint}</span>
            </button>
          );
        })}
      </div>

      <div
        className="transfer-panel"
        id={`transfer-panel-${transferTab}`}
        role="tabpanel"
        aria-labelledby={`transfer-tab-${transferTab}`}
      >
        {transferTab === 'backup' && (
          <>
            <div className="transfer-panel-intro">
              <h3 className="serif form-subhead">Choose a backup format</h3>
              <p className="hint">
                Both downloads are ready now. Choose the full backup when you need images and
                documents too.
              </p>
            </div>
            <div className="backup-choice-grid">
              <article
                className="card backup-choice full-backup-card"
                aria-labelledby="full-backup-title"
              >
                <div className="backup-choice-head">
                  <span className="backup-choice-icon" aria-hidden="true">
                    <IconDownload size={20} />
                  </span>
                  <div>
                    <span className="tag backup-choice-tag">{FULL_BACKUP_CHOICE.badge}</span>
                    <h3 id="full-backup-title">{FULL_BACKUP_CHOICE.title}</h3>
                  </div>
                </div>
                <p className="transfer-copy">{FULL_BACKUP_CHOICE.summary}</p>
                <ul className="backup-includes">
                  {FULL_BACKUP_CHOICE.includes.map((item) => (
                    <li key={item}>
                      <IconCheck size={14} /> <span>{item}</span>
                    </li>
                  ))}
                </ul>
                <p className="backup-excludes">
                  <strong>Not included:</strong> {FULL_BACKUP_CHOICE.excludes.join('; ')}.
                </p>
                <p className="full-backup-limits">{fullBackupLimitsSummary(fullConfig)}</p>
                {orphanWarning && (
                  <p className="transfer-warning transfer-orphan-warning" role="status">
                    {orphanWarning}
                  </p>
                )}
                {!isOwner && (
                  <p className="hint transfer-hint">
                    Only a household admin can download or restore full backups.
                  </p>
                )}
                <div className="backup-choice-actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => void handleFullBackupDownload()}
                    disabled={busy !== null || !isOwner}
                  >
                    {busy === 'full-download' ? (
                      'Checking full backup…'
                    ) : (
                      <>
                        <IconDownload size={16} /> {FULL_BACKUP_CHOICE.action}
                      </>
                    )}
                  </button>
                </div>
                {busy === 'full-download' && (
                  <div className="full-backup-progress" role="status" aria-live="polite">
                    <div
                      className="upload-progress is-indeterminate"
                      role="progressbar"
                      aria-label="Checking full backup"
                      aria-valuetext="Checking full backup"
                    >
                      <span />
                    </div>
                    <span className="hint">Preflighting stored files and limits…</span>
                  </div>
                )}
              </article>

              <article className="card backup-choice" aria-labelledby="json-backup-title">
                <div className="backup-choice-head">
                  <span className="backup-choice-icon" aria-hidden="true">
                    <IconDownload size={20} />
                  </span>
                  <div>
                    <span className="tag backup-choice-tag">{JSON_BACKUP_CHOICE.badge}</span>
                    <h3 id="json-backup-title">{JSON_BACKUP_CHOICE.title}</h3>
                  </div>
                </div>
                <p className="transfer-copy">{JSON_BACKUP_CHOICE.summary}</p>
                <ul className="backup-includes">
                  {JSON_BACKUP_CHOICE.includes.map((item) => (
                    <li key={item}>
                      <IconCheck size={14} /> <span>{item}</span>
                    </li>
                  ))}
                </ul>
                <p className="backup-excludes">
                  <strong>Not included:</strong> {JSON_BACKUP_CHOICE.excludes.join('; ')}.
                </p>
                <div className="backup-choice-actions">
                  <button
                    type="button"
                    className="btn-quiet"
                    onClick={() => void handleExportJson()}
                    disabled={busy !== null}
                  >
                    {busy === 'json' ? (
                      'Preparing backup…'
                    ) : (
                      <>
                        <IconDownload size={16} /> {JSON_BACKUP_CHOICE.action}
                      </>
                    )}
                  </button>
                </div>
              </article>
            </div>
          </>
        )}

        {transferTab === 'restore' && (
          <>
            <div className="transfer-panel-intro">
              <h3 className="serif form-subhead">Restore or import a backup</h3>
              <p className="hint">
                Full backup restores ledger data and uploaded files together. JSON import
                restores ledger data only and lets you merge or replace.
              </p>
            </div>
            <div className="restore-choice-grid">
              <article
                className="card restore-card full-restore-card"
                aria-labelledby="full-restore-title"
              >
                <div className="backup-choice-head">
                  <span className="backup-choice-icon" aria-hidden="true">
                    <IconUpload size={20} />
                  </span>
                  <div>
                    <span className="tag backup-choice-tag">Complete restore</span>
                    <h3 id="full-restore-title">Restore full backup (ZIP)</h3>
                  </div>
                </div>
                <p className="transfer-copy">
                  Use a full backup ZIP downloaded from Wealth Tracker to restore the ledger and
                  replace uploaded files.
                </p>
                <div className="transfer-warning" role="note">
                  <strong>Destructive replace:</strong> replaces this household&apos;s entire
                  ledger, asset images and attached documents with the archive. Other households,
                  login accounts, sessions, agent/OAuth tokens and global metal rates are
                  untouched. Everything is validated before changes; any failure leaves current
                  data and uploads unchanged. Type <code>REPLACE</code> and re-enter your current
                  password to proceed.
                </div>
                <FileField
                  id="full-restore-file"
                  inputRef={fullFileInputRef}
                  label="Full backup file (.zip)"
                  accept=".zip,application/zip"
                  file={fullFile}
                  disabled={busy !== null || !isOwner}
                  onChange={handleFullFileChange}
                  onClear={clearFullFile}
                />
                <div className="full-restore-fields">
                  <div className="field">
                    <label className="field-label" htmlFor="full-restore-confirm">
                      Type REPLACE to confirm
                    </label>
                    <input
                      id="full-restore-confirm"
                      ref={fullConfirmRef}
                      className="input"
                      type="text"
                      value={fullConfirm}
                      onChange={(event) => {
                        setFullConfirm(event.target.value);
                        setFullFieldError(null);
                        setError(null);
                      }}
                      placeholder={FULL_RESTORE_CONFIRMATION}
                      autoComplete="off"
                      spellCheck={false}
                      maxLength={32}
                      disabled={busy !== null || !isOwner}
                      aria-invalid={fullFieldError === 'confirmation' || undefined}
                      aria-describedby="full-restore-confirm-hint"
                    />
                    <p className="hint" id="full-restore-confirm-hint">
                      Exact uppercase {FULL_RESTORE_CONFIRMATION} is required.
                    </p>
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="full-restore-password">
                      Current account password
                    </label>
                    <input
                      id="full-restore-password"
                      ref={fullPasswordRef}
                      className="input"
                      type="password"
                      value={fullPassword}
                      onChange={(event) => {
                        setFullPassword(event.target.value);
                        setFullFieldError(null);
                        setError(null);
                      }}
                      autoComplete="current-password"
                      maxLength={128}
                      disabled={busy !== null || !isOwner}
                      aria-invalid={fullFieldError === 'password' || undefined}
                      aria-describedby="full-restore-password-hint"
                    />
                    <p className="hint" id="full-restore-password-hint">
                      Re-verified on the server for this restore; never stored or logged.
                    </p>
                  </div>
                </div>
                <div className="form-actions transfer-import-actions">
                  <button
                    type="button"
                    className="btn-danger"
                    onClick={() => void handleFullRestore()}
                    disabled={busy !== null || !isOwner || !fullFile}
                  >
                    {busy === 'full-restore' ? 'Restoring full backup…' : 'Restore full backup'}
                  </button>
                </div>
                {busy === 'full-restore' && (
                  <div className="full-backup-progress" role="status" aria-live="polite">
                    <div
                      className="upload-progress"
                      role="progressbar"
                      aria-label="Restoring full backup"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={restoreProgress}
                    >
                      <span style={{ width: `${restoreProgress}%` }} />
                    </div>
                    <span className="hint">
                      {restoreProgress < 100
                        ? `Uploading… ${restoreProgress}%`
                        : 'Validating archive and restoring…'}
                    </span>
                  </div>
                )}
              </article>

              <article
                className="card restore-card json-restore-card"
                aria-labelledby="json-restore-title"
              >
                <div className="backup-choice-head">
                  <span className="backup-choice-icon" aria-hidden="true">
                    <IconUpload size={20} />
                  </span>
                  <div>
                    <span className="tag backup-choice-tag">No media</span>
                    <h3 id="json-restore-title">Import JSON backup (no media)</h3>
                  </div>
                </div>
                <p className="transfer-copy">
                  Restore ledger data from a JSON backup without changing uploaded images or
                  documents. Choose merge to keep existing records, or replace to start clean.
                </p>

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
                        Preserves existing data. Reuses or creates family members, skips duplicate
                        custom views, updates income and unlocked snapshots, and adds assets,
                        loans and policies as new records.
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
                        snapshots, views, family members and activity) before restoring the JSON.
                        Login accounts and sessions stay.
                      </small>
                    </span>
                  </label>
                </fieldset>

                {mode === 'replace' && (
                  <>
                    <div className="transfer-warning" role="note">
                      <strong>Replace removes current records:</strong> uploaded image and
                      document files are not restored by JSON import. Use a full backup restore
                      to bring media back.
                    </div>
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
                  </>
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
              </article>
            </div>
          </>
        )}

        {transferTab === 'csv' && (
          <>
            <div className="transfer-panel-intro">
              <h3 className="serif form-subhead">CSV tools</h3>
              <p className="hint">
                Export individual modules as flat CSV, or add records in bulk with a template and
                preview before importing.
              </p>
            </div>
            <div className="csv-tools-grid">
              <section className="card csv-tool-card" aria-labelledby="csv-export-title">
                <div className="card-head">
                  <div>
                    <h3 id="csv-export-title">Export CSV</h3>
                    <p className="card-sub">
                      Flat UTF-8 CSV with paise amounts, ISO dates and JSON-encoded nested
                      fields.
                    </p>
                  </div>
                </div>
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
              </section>

              <section
                className="card csv-tool-card csv-import-card"
                aria-labelledby="csv-import-title"
              >
                <div className="card-head">
                  <div>
                    <h3 id="csv-import-title">Import CSV</h3>
                    <p className="card-sub">
                      Choose the matching module, download its template and add one row per
                      record.
                    </p>
                  </div>
                </div>
                <p className="transfer-copy">
                  Amounts are integer paise, dates use <code>YYYY-MM-DD</code>, months use{' '}
                  <code>YYYY-MM</code>, and nested fields are JSON objects. History rows match a
                  unique active parent asset, loan or policy name in this household, with
                  non-decreasing dates per parent and no future-dated payments or premiums.
                  Owner fields on assets, loans, policies and income must reference an existing
                  family member. Each import is all-or-nothing, and previews never change saved
                  data.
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
                    {csvFile && csvHeaders.length > 0 && (
                      <div className="csv-column-mapping" aria-label="CSV column mapping">
                        <h5 className="transfer-step-title">Match your columns</h5>
                        <p className="hint">Map each Wealth Tracker field to the matching column in your file. Unmapped optional fields stay blank.</p>
                        {CSV_COLUMNS[importModule].map((field) => {
                          const required = CSV_REQUIRED_COLUMNS[importModule].includes(field);
                          return (
                            <label className="csv-column-map-row" key={field}>
                              <span>{field}{required ? ' · required' : ''}</span>
                              <select
                                className="input"
                                value={columnMapping[field] ?? ''}
                                onChange={(event) => setMappedColumn(field, event.target.value)}
                                aria-label={`Map ${field}`}
                              >
                                <option value="">Do not import</option>
                                {csvHeaders.filter(Boolean).map((header) => (
                                  <option key={header} value={header}>{header}</option>
                                ))}
                              </select>
                            </label>
                          );
                        })}
                      </div>
                    )}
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
                        <h4
                          ref={csvPreviewHeadingRef}
                          tabIndex={-1}
                          className="csv-preview-title"
                        >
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
              </section>
            </div>
          </>
        )}
      </div>

      <iframe
        ref={fullDownloadFrameRef}
        name={FULL_DOWNLOAD_FRAME_NAME}
        title="Full backup download"
        aria-hidden="true"
        tabIndex={-1}
        src="about:blank"
        style={{
          position: 'fixed',
          left: -10000,
          top: -10000,
          width: 1,
          height: 1,
          opacity: 0,
          pointerEvents: 'none',
          border: 0,
        }}
        onLoad={handleFullDownloadFrameLoad}
      />
    </section>
  );
}
