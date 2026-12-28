import { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  api,
  errorMessage,
  type DocumentEntityKind,
  type EntityDocument,
} from '../api';
import { removeThisTitle } from '../copy';
import { formatDateTime } from '../format';
import {
  classifyImageType,
  imageTypeForFile,
  prepareImageForUpload,
} from '../imageCapture';
import { CameraUploadActions, type UploadSource } from './CameraUploadActions';
import { ConfirmPanel } from './ConfirmPanel';
import { UploadPreviewSheet, type UploadPreviewItem } from './UploadPreview';
import { IconDownload, IconFileText } from './icons';
import { ErrorBlock, ErrorNote, Loading, Notice } from './ui';

const DEFAULT_MAX_DOCUMENTS = 10;
const DEFAULT_MAX_BYTES = 10 * 1024 * 1024;
const DEFAULT_MAX_BATCH_BYTES = 100 * 1024 * 1024;
const ACCEPTED_TYPES = [
  'application/pdf',
  'image/jpeg',
  'image/png',
  'image/webp',
  'text/plain',
];
const ACCEPTED_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png', '.webp', '.txt'];
const SELECTABLE_TYPES = [...ACCEPTED_TYPES, 'image/heic', 'image/heif'];
const SELECTABLE_EXTENSIONS = [...ACCEPTED_EXTENSIONS, '.heic', '.heif'];
const ACCEPT_ATTR =
  '.pdf,.jpg,.jpeg,.png,.webp,.txt,application/pdf,image/jpeg,image/png,image/webp,text/plain';

function sizeLimitLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    const mb = bytes / (1024 * 1024);
    return `${Number.isInteger(mb) ? mb : mb.toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function fileSizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${bytes} B`;
}

function documentTypeLabel(contentType: string): string {
  if (contentType === 'application/pdf') return 'PDF';
  if (contentType === 'image/jpeg') return 'JPEG';
  if (contentType === 'image/png') return 'PNG';
  if (contentType === 'image/webp') return 'WebP';
  if (contentType === 'text/plain') return 'Text';
  return 'Document';
}

function hasAllowedType(file: File): boolean {
  const declared = file.type.split(';', 1)[0].trim().toLowerCase();
  if (declared) return ACCEPTED_TYPES.includes(declared);
  const lower = file.name.trim().toLowerCase();
  return ACCEPTED_EXTENSIONS.some((extension) => lower.endsWith(extension));
}

function hasSelectableType(file: File): boolean {
  const declared = file.type.split(';', 1)[0].trim().toLowerCase();
  if (declared) return SELECTABLE_TYPES.includes(declared);
  const lower = file.name.trim().toLowerCase();
  return SELECTABLE_EXTENSIONS.some((extension) => lower.endsWith(extension));
}

function shouldPrepareImage(file: File): boolean {
  return classifyImageType(imageTypeForFile(file)) !== 'unsupported';
}

function revokePreviewUrls(items: UploadPreviewItem[]) {
  for (const item of items) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
  }
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

interface PendingUpload {
  source: UploadSource;
  items: UploadPreviewItem[];
}

/** Private document attachments for an asset, loan or insurance policy. */
export function DocumentsPanel({
  kind,
  entityId,
  embedded = false,
}: {
  kind: DocumentEntityKind;
  entityId: number;
  embedded?: boolean;
}) {
  const headingId = useId();
  const inputId = useId();
  const cameraId = useId();
  const hintId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const loadSequence = useRef(0);
  const focusAfterDelete = useRef(false);
  const [documents, setDocuments] = useState<EntityDocument[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [progress, setProgress] = useState(0);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [downloadingId, setDownloadingId] = useState<number | null>(null);
  const [confirming, setConfirming] = useState<EntityDocument | null>(null);
  const [pending, setPending] = useState<PendingUpload | null>(null);
  const [pendingError, setPendingError] = useState<string | null>(null);
  const deleteButtons = useRef(new Map<number, HTMLButtonElement | null>());
  const restoreDeleteFocusId = useRef<number | null>(null);
  const [limits, setLimits] = useState({
    maxDocuments: DEFAULT_MAX_DOCUMENTS,
    maxBytes: DEFAULT_MAX_BYTES,
    maxBatchBytes: DEFAULT_MAX_BATCH_BYTES,
  });
  const cameraInputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current;
    setError(null);
    try {
      const rows = await api.listEntityDocuments(kind, entityId);
      if (sequence !== loadSequence.current) return;
      setDocuments(rows);
    } catch (err) {
      if (sequence !== loadSequence.current) return;
      setError(errorMessage(err));
    } finally {
      if (sequence === loadSequence.current) setLoading(false);
    }
  }, [kind, entityId]);

  useEffect(() => {
    setLoading(true);
    setDocuments(null);
    setNotice(null);
    setError(null);
    setConfirming(null);
    setPending(null);
    setPendingError(null);
    void load();
    return () => {
      loadSequence.current += 1;
    };
  }, [load]);

  useEffect(() => {
    if (!pending) return;
    const urls = pending.items.flatMap((item) => (item.previewUrl ? [item.previewUrl] : []));
    return () => {
      for (const url of urls) URL.revokeObjectURL(url);
    };
  }, [pending]);

  function retryLoad() {
    setLoading(true);
    setError(null);
    void load();
  }

  useEffect(() => {
    if (confirming) return;
    if (restoreDeleteFocusId.current !== null) {
      const id = restoreDeleteFocusId.current;
      restoreDeleteFocusId.current = null;
      deleteButtons.current.get(id)?.focus();
      return;
    }
    if (focusAfterDelete.current) {
      focusAfterDelete.current = false;
      headingRef.current?.focus({ preventScroll: true });
    }
  }, [confirming, documents]);

  useEffect(() => {
    let cancelled = false;
    api
      .documentConfig()
      .then((config) => {
        if (cancelled) return;
        setLimits({
          maxDocuments: config.upload_max_documents_per_entity,
          maxBytes: config.upload_max_document_bytes,
          maxBatchBytes:
            config.upload_max_document_batch_bytes ?? DEFAULT_MAX_BATCH_BYTES,
        });
      })
      .catch(() => {
        // Fall back to the documented defaults if the config endpoint is unavailable.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function validateSelection(files: File[], existingCount: number): string | null {
    if (files.length === 0) return 'Choose one or more documents.';
    if (existingCount + files.length > limits.maxDocuments) {
      return `Each ${kind === 'insurance_policy' ? 'policy' : kind} can have up to ${limits.maxDocuments} documents.`;
    }
    for (const file of files) {
      if (!hasSelectableType(file)) {
        return `${file.name}: only PDF, JPG/JPEG, PNG, WebP, HEIC and plain-text documents are supported.`;
      }
      if (file.size === 0) return `${file.name}: the file is empty.`;
    }
    return null;
  }

  function validateFiles(files: File[], existingCount: number): string | null {
    if (files.length === 0) return 'Choose one or more documents.';
    if (existingCount + files.length > limits.maxDocuments) {
      return `Each ${kind === 'insurance_policy' ? 'policy' : kind} can have up to ${limits.maxDocuments} documents.`;
    }
    for (const file of files) {
      if (!hasAllowedType(file)) {
        return `${file.name}: only PDF, JPG/JPEG, PNG, WebP and plain-text documents are supported.`;
      }
      if (file.size > limits.maxBytes) {
        return `${file.name}: each document must be ${sizeLimitLabel(limits.maxBytes)} or smaller.`;
      }
      if (file.size === 0) return `${file.name}: the file is empty.`;
    }
    const totalBytes = files.reduce((total, file) => total + file.size, 0);
    if (totalBytes > limits.maxBatchBytes) {
      return `Selected documents total ${sizeLimitLabel(totalBytes)}; each upload can be at most ${sizeLimitLabel(limits.maxBatchBytes)}.`;
    }
    return null;
  }

  async function handleFiles(files: File[], source: UploadSource) {
    if (files.length === 0 || uploading || preparing) return;
    setNotice(null);
    setError(null);
    setPendingError(null);
    const selectionError = validateSelection(files, documents?.length ?? 0);
    if (selectionError) {
      setError(selectionError);
      return;
    }
    setPreparing(true);
    const prepared: UploadPreviewItem[] = [];
    try {
      for (const file of files) {
        if (shouldPrepareImage(file)) {
          const result = await prepareImageForUpload(file);
          prepared.push({
            file: result.file,
            previewUrl: URL.createObjectURL(result.file),
            originalBytes: result.originalBytes,
            bytes: result.bytes,
            wasResized: result.wasResized,
            wasConverted: result.wasConverted,
            isImage: true,
          });
        } else {
          prepared.push({
            file,
            previewUrl: null,
            originalBytes: file.size,
            bytes: file.size,
            wasResized: false,
            wasConverted: false,
            isImage: false,
          });
        }
      }
      const validation = validateFiles(
        prepared.map((item) => item.file),
        documents?.length ?? 0,
      );
      if (validation) {
        revokePreviewUrls(prepared);
        setError(validation);
        return;
      }
      setPending({ source, items: prepared });
    } catch (err) {
      revokePreviewUrls(prepared);
      setError(errorMessage(err));
    } finally {
      setPreparing(false);
    }
  }

  async function uploadPending() {
    if (!pending || uploading) return;
    const files = pending.items.map((item) => item.file);
    setPendingError(null);
    setUploading(true);
    setProgress(0);
    try {
      const uploaded = await api.uploadEntityDocuments(kind, entityId, files, setProgress);
      setPending(null);
      setNotice(
        `${uploaded.length} ${uploaded.length === 1 ? 'document' : 'documents'} uploaded.`,
      );
      await load();
    } catch (err) {
      setPendingError(errorMessage(err));
    } finally {
      setUploading(false);
      setProgress(0);
    }
  }

  function cancelPending() {
    if (uploading) return;
    setPending(null);
    setPendingError(null);
  }

  function retakePhoto() {
    if (uploading) return;
    setPending(null);
    setPendingError(null);
    cameraInputRef.current?.click();
  }

  async function handleDownload(document: EntityDocument) {
    if (downloadingId !== null) return;
    setNotice(null);
    setError(null);
    setDownloadingId(document.id);
    try {
      const { blob, filename } = await api.downloadEntityDocument(document);
      const safeName = filename || document.original_name || 'document';
      saveBlob(blob, safeName);
      setNotice(`Downloaded ${safeName}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDownloadingId(null);
    }
  }

  async function handleDelete(document: EntityDocument) {
    if (deletingId !== null) return;
    setNotice(null);
    setError(null);
    setDeletingId(document.id);
    try {
      await api.deleteEntityDocument(kind, entityId, document.id);
      focusAfterDelete.current = true;
      if (confirming?.id === document.id) setConfirming(null);
      setNotice(`${document.original_name} removed.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDeletingId(null);
    }
  }

  const remaining = limits.maxDocuments - (documents?.length ?? 0);
  const limitLabel = sizeLimitLabel(limits.maxBytes);
  const batchLabel = sizeLimitLabel(limits.maxBatchBytes);
  const batchNote =
    limits.maxBatchBytes < limits.maxDocuments * limits.maxBytes
      ? ` (up to ${batchLabel} per upload)`
      : '';
  const entityLabel = kind === 'insurance_policy' ? 'policy' : kind;
  const intro = `Supporting records for this ${entityLabel}. Up to ${limits.maxDocuments} documents, ${limitLabel} each${batchNote}. PDF, JPG/JPEG, PNG, WebP, HEIC or plain text. Large photos are resized to a 2048px long edge before upload and HEIC photos are converted to JPEG. Files stay private to your household and download as attachments.`;

  const body = (
    <>
      {embedded ? (
        <h3 ref={headingRef} tabIndex={-1} className="serif form-subhead" id={headingId}>
          Documents
        </h3>
      ) : (
        <h2 ref={headingRef} tabIndex={-1} className="serif" id={headingId}>
          Documents
        </h2>
      )}
      <p className="section-intro">{intro}</p>
      {notice && <Notice>{notice}</Notice>}
      {error && documents !== null && <ErrorNote message={error} />}
      {error && documents === null && !loading && (
        <ErrorBlock message={error} onRetry={retryLoad} />
      )}
      {remaining > 0 && (
        <CameraUploadActions
          pickerId={inputId}
          cameraId={cameraId}
          pickerAccept={ACCEPT_ATTR}
          multiple
          pickerLabel="Choose documents"
          pickerAriaLabel="Choose documents from device"
          busy={uploading || preparing}
          busyLabel={preparing ? 'Preparing…' : 'Uploading…'}
          disabled={uploading || preparing || deletingId !== null}
          hintId={hintId}
          hint={
            <>
              {remaining} {remaining === 1 ? 'document' : 'documents'} remaining · up to{' '}
              {limitLabel} each
            </>
          }
          className="document-upload-row"
          onFiles={(files, source) => void handleFiles(files, source)}
          cameraInputRef={cameraInputRef}
        />
      )}
      {uploading && (
        <div className="image-upload-progress">
          <div
            className="upload-progress"
            role="progressbar"
            aria-label="Uploading documents"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
          >
            <span style={{ width: `${progress}%` }} />
          </div>
          <span className="hint">Uploading… {progress}%</span>
        </div>
      )}

      {loading ? (
        <Loading label="Loading documents…" />
      ) : documents && documents.length > 0 ? (
        <>
          {remaining <= 0 && (
            <p className="hint document-limit-hint">
              Document limit reached ({limits.maxDocuments}). Remove a document to upload another.
            </p>
          )}
          <ul className="document-list" aria-label="Uploaded documents">
            {documents.map((document) => (
              <li key={document.id} className="document-row">
                <span className="document-icon" aria-hidden="true">
                  <IconFileText size={20} />
                </span>
                <div className="document-main">
                  <div className="document-name" title={document.original_name}>
                    {document.original_name}
                  </div>
                  <div className="document-meta muted small">
                    {documentTypeLabel(document.content_type)} ·{' '}
                    {fileSizeLabel(document.size_bytes)} ·{' '}
                    {formatDateTime(document.created_at)}
                    {document.uploaded_by ? ` · Uploaded by ${document.uploaded_by}` : ''}
                  </div>
                </div>
                {confirming?.id === document.id ? (
                  <ConfirmPanel
                    title={removeThisTitle('document')}
                    headingLevel={3}
                    className="document-confirm confirm-panel confirm-panel-danger"
                    onCancel={() => {
                      if (deletingId === document.id) return;
                      restoreDeleteFocusId.current = document.id;
                      setConfirming(null);
                    }}
                    busy={deletingId === document.id}
                  >
                    <div className="document-row-actions">
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        onClick={() => void handleDelete(document)}
                        disabled={deletingId === document.id}
                        aria-label={`Confirm remove ${document.original_name}`}
                      >
                        {deletingId === document.id ? 'Removing…' : 'Remove'}
                      </button>
                      <button
                        type="button"
                        className="btn-quiet btn-sm"
                        onClick={() => {
                          restoreDeleteFocusId.current = document.id;
                          setConfirming(null);
                        }}
                        disabled={deletingId === document.id}
                      >
                        Cancel
                      </button>
                    </div>
                  </ConfirmPanel>
                ) : (
                  <div className="document-row-actions">
                    <button
                      type="button"
                      className="btn-quiet btn-sm"
                      onClick={() => void handleDownload(document)}
                      disabled={downloadingId === document.id}
                      aria-label={`Download ${document.original_name}`}
                    >
                      <IconDownload size={14} />
                      {downloadingId === document.id ? 'Downloading…' : 'Download'}
                    </button>
                    <button
                      type="button"
                      ref={(element) => {
                        deleteButtons.current.set(document.id, element);
                      }}
                      className="btn-quiet btn-sm danger-text"
                      onClick={() => {
                        setNotice(null);
                        setError(null);
                        setConfirming(document);
                      }}
                      disabled={deletingId !== null}
                      aria-label={`Remove ${document.original_name}`}
                    >
                      Remove
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      ) : documents ? (
        <p className="muted image-empty">
          No documents yet. Upload PDFs, images or plain-text records to keep them with this{' '}
          {entityLabel}.
        </p>
      ) : null}

      <UploadPreviewSheet
        open={Boolean(pending)}
        title={pending?.source === 'camera' ? 'Photo preview' : 'Document preview'}
        lede={
          pending?.source === 'camera'
            ? 'Review this photo before uploading.'
            : pending && pending.items.length > 1
              ? 'Review the selected documents before uploading.'
              : 'Review this document before uploading.'
        }
        items={pending?.items ?? []}
        busy={uploading}
        progress={progress}
        error={pendingError}
        primaryLabel={pending?.source === 'camera' ? 'Use photo' : 'Upload'}
        secondaryLabel={pending?.source === 'camera' ? 'Retake' : 'Cancel'}
        onPrimary={() => void uploadPending()}
        onSecondary={pending?.source === 'camera' ? retakePhoto : cancelPending}
        onClose={uploading ? () => undefined : cancelPending}
      />
    </>
  );

  if (embedded) {
    return (
      <div className="documents-panel documents-panel-embedded" role="region" aria-label="Documents">
        {body}
      </div>
    );
  }
  return (
    <section className="section image-section documents-section" aria-labelledby={headingId}>
      {body}
    </section>
  );
}
