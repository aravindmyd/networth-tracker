import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { api, errorMessage, type AssetImage } from '../api';
import { formatDateTime } from '../format';
import { ErrorNote, Loading, Notice, Sheet } from './ui';

const DEFAULT_MAX_IMAGES = 5;
const DEFAULT_MAX_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

function sizeLimitLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(bytes % (1024 * 1024) === 0 ? 0 : 1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

function fileSizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

/** Image gallery + upload/delete controls for an asset (JPEG/PNG/WebP, max 5 × 5 MB). */
export function AssetImages({
  assetId,
  canEdit = true,
  embedded = false,
}: {
  assetId: number;
  canEdit?: boolean;
  embedded?: boolean;
}) {
  const [images, setImages] = useState<AssetImage[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [preview, setPreview] = useState<AssetImage | null>(null);
  const [limits, setLimits] = useState({
    maxImages: DEFAULT_MAX_IMAGES,
    maxBytes: DEFAULT_MAX_BYTES,
  });
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await api.listAssetImages(assetId);
      setImages(rows);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [assetId]);

  useEffect(() => {
    setLoading(true);
    setImages(null);
    setPreview(null);
    void load();
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    api
      .uploadConfig()
      .then((config) => {
        if (cancelled) return;
        setLimits({
          maxImages: config.upload_max_images_per_asset,
          maxBytes: config.upload_max_image_bytes,
        });
      })
      .catch(() => {
        // Fall back to documented defaults if the config endpoint is unavailable.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function validateFiles(files: File[], existingCount: number): string | null {
    if (files.length === 0) return 'Choose one or more images.';
    if (existingCount + files.length > limits.maxImages) {
      return `Each item can have up to ${limits.maxImages} images.`;
    }
    for (const file of files) {
      if (!ACCEPTED_TYPES.includes(file.type)) {
        return `${file.name}: only JPEG, PNG and WebP images are supported.`;
      }
      if (file.size > limits.maxBytes) {
        return `${file.name}: each image must be ${sizeLimitLabel(limits.maxBytes)} or smaller.`;
      }
      if (file.size === 0) return `${file.name}: the file is empty.`;
    }
    return null;
  }

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length === 0 || uploading) return;
    setNotice(null);
    setError(null);
    const validation = validateFiles(files, images?.length ?? 0);
    if (validation) {
      setError(validation);
      event.target.value = '';
      return;
    }
    setUploading(true);
    setProgress(0);
    try {
      const uploaded = await api.uploadAssetImages(assetId, files, setProgress);
      setNotice(`${uploaded.length} ${uploaded.length === 1 ? 'image' : 'images'} uploaded.`);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setUploading(false);
      setProgress(0);
      event.target.value = '';
    }
  }

  async function handleDelete(image: AssetImage) {
    if (deletingId !== null) return;
    setNotice(null);
    setError(null);
    setDeletingId(image.id);
    try {
      await api.deleteAssetImage(assetId, image.id);
      if (preview?.id === image.id) setPreview(null);
      setNotice('Image removed.');
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDeletingId(null);
    }
  }

  const remaining = limits.maxImages - (images?.length ?? 0);

  const body = (
    <>
      {embedded ? (
        <h3 className="serif form-subhead" id={`asset-images-${assetId}`}>
          Images
        </h3>
      ) : (
        <h2 className="serif" id={`asset-images-${assetId}`}>
          Images
        </h2>
      )}
      <p className="section-intro muted">
        Optional photos of this item. Up to {limits.maxImages} images, JPEG or PNG or WebP,{' '}
        {sizeLimitLabel(limits.maxBytes)} maximum each.
      </p>
      {notice && <Notice>{notice}</Notice>}
      {error && <ErrorNote message={error} />}
      {canEdit && remaining > 0 && (
        <div className="image-upload-row">
          <input
            ref={inputRef}
            id={`asset-images-input-${assetId}`}
            className="sr-only"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            onChange={(event) => void handleUpload(event)}
            disabled={uploading}
          />
          <label
            htmlFor={`asset-images-input-${assetId}`}
            className={`btn-quiet file-picker-trigger${uploading ? ' is-disabled' : ''}`}
            aria-disabled={uploading}
          >
            {uploading ? 'Uploading…' : 'Add images'}
          </label>
          <span className="hint image-upload-hint">
            {remaining} {remaining === 1 ? 'image' : 'images'} remaining
          </span>
        </div>
      )}
      {uploading && (
        <div className="image-upload-progress">
          <div
            className="upload-progress"
            role="progressbar"
            aria-label="Uploading images"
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
        <Loading label="Loading images…" />
      ) : images && images.length > 0 ? (
        <ul className="image-gallery" aria-label="Uploaded images">
          {images.map((image) => (
            <li key={image.id} className="image-card">
              <button
                type="button"
                className="image-thumb-button"
                onClick={() => setPreview(image)}
                aria-label={`Preview ${image.original_name}`}
              >
                <img src={image.url} alt={image.original_name} loading="lazy" />
              </button>
              <div className="image-card-meta">
                <span className="image-card-name" title={image.original_name}>
                  {image.original_name}
                </span>
                <span className="muted small">
                  {fileSizeLabel(image.size_bytes)} · {formatDateTime(image.created_at)}
                </span>
              </div>
              <div className="image-card-actions">
                <button
                  type="button"
                  className="btn-quiet btn-sm"
                  onClick={() => setPreview(image)}
                >
                  View
                </button>
                {canEdit && (
                  <button
                    type="button"
                    className="btn-quiet btn-sm danger-text"
                    onClick={() => void handleDelete(image)}
                    disabled={deletingId === image.id}
                    aria-label={`Delete ${image.original_name}`}
                  >
                    {deletingId === image.id ? 'Deleting…' : 'Delete'}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : images ? (
        <p className="muted image-empty">
          No images yet.{' '}
          {canEdit && remaining > 0
            ? 'Add photos to keep a visual record of the item.'
            : 'No images have been added.'}
        </p>
      ) : null}

      <Sheet
        open={Boolean(preview)}
        title={preview?.original_name ?? 'Image'}
        onClose={() => setPreview(null)}
        size="wide"
      >
        {preview && (
          <div className="image-preview">
            <img className="image-preview-full" src={preview.url} alt={preview.original_name} />
            <p className="muted small">
              {fileSizeLabel(preview.size_bytes)} · {formatDateTime(preview.created_at)}
            </p>
          </div>
        )}
      </Sheet>
    </>
  );

  if (embedded) {
    return (
      <section
        className="image-section documents-panel-embedded"
        aria-labelledby={`asset-images-${assetId}`}
      >
        {body}
      </section>
    );
  }

  return (
    <section className="section image-section" aria-labelledby={`asset-images-${assetId}`}>
      {body}
    </section>
  );
}
