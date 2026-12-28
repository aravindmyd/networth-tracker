import { ErrorNote, Sheet } from './ui';
import { IconFileText } from './icons';

export interface UploadPreviewItem {
  file: File;
  previewUrl: string | null;
  originalBytes: number;
  bytes: number;
  wasResized: boolean;
  wasConverted: boolean;
  isImage: boolean;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${bytes} B`;
}

function sizeSummary(item: UploadPreviewItem): string {
  if (!item.wasResized && !item.wasConverted) return formatBytes(item.bytes);
  const changes = [
    item.wasResized ? 'Resized' : null,
    item.wasConverted ? 'Converted' : null,
  ].filter((change): change is string => change !== null);
  return `Original ${formatBytes(item.originalBytes)} · ${changes.join(' and ')} ${formatBytes(item.bytes)}`;
}

export function UploadPreviewSheet({
  open,
  title,
  lede,
  items,
  busy = false,
  progress = 0,
  error,
  primaryLabel,
  secondaryLabel,
  onPrimary,
  onSecondary,
  onClose,
}: {
  open: boolean;
  title: string;
  lede: string;
  items: UploadPreviewItem[];
  busy?: boolean;
  progress?: number;
  error?: string | null;
  primaryLabel: string;
  secondaryLabel: string;
  onPrimary: () => void;
  onSecondary: () => void;
  onClose: () => void;
}) {
  return (
    <Sheet open={open} title={title} onClose={onClose} size="wide" closeDisabled={busy}>
      <div className="upload-preview">
        <p className="sheet-lede" role="status">
          {lede}
        </p>
        {error && <ErrorNote message={error} />}
        <ul className="upload-preview-list" aria-label="Files to upload">
          {items.map((item, index) => (
            <li
              key={`${item.file.name}-${item.file.lastModified}-${index}`}
              className="upload-preview-item"
            >
              <span className="upload-preview-thumb">
                {item.previewUrl ? (
                  <img src={item.previewUrl} alt={`Preview of ${item.file.name}`} />
                ) : (
                  <span aria-hidden="true">
                    <IconFileText size={28} />
                  </span>
                )}
              </span>
              <span className="upload-preview-meta">
                <span className="upload-preview-name">{item.file.name}</span>
                <span className="muted small">{sizeSummary(item)}</span>
              </span>
            </li>
          ))}
        </ul>
        {busy && (
          <div className="image-upload-progress">
            <div
              className="upload-progress"
              role="progressbar"
              aria-label="Uploading selected files"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progress}
            >
              <span style={{ width: `${progress}%` }} />
            </div>
            <span className="hint">Uploading… {progress}%</span>
          </div>
        )}
        <div className="sheet-actions upload-preview-actions">
          <button
            type="button"
            className="btn"
            data-autofocus
            onClick={onPrimary}
            disabled={busy}
          >
            {busy ? 'Uploading…' : primaryLabel}
          </button>
          <button type="button" className="btn-quiet" onClick={onSecondary} disabled={busy}>
            {secondaryLabel}
          </button>
        </div>
      </div>
    </Sheet>
  );
}
