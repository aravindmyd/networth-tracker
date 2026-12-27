import { useCallback, useEffect, useRef, useState } from 'react';
import { api, errorMessage, type AssetImage } from '../api';
import { formatDateTime } from '../format';
import {
  classifyImageType,
  imageTypeForFile,
  prepareImageForUpload,
} from '../imageCapture';
import { CameraUploadActions, type UploadSource } from './CameraUploadActions';
import { UploadPreviewSheet, type UploadPreviewItem } from './UploadPreview';
import { ErrorNote, Loading, Notice, Sheet } from './ui';

const DEFAULT_MAX_IMAGES = 5;
const DEFAULT_MAX_BYTES = 5 * 1024 * 1024;

function sizeLimitLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(bytes % (1024 * 1024) === 0 ? 0 : 1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

function fileSizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function revokePreviewUrls(items: UploadPreviewItem[]) {
  for (const item of items) {
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
  }
}

interface PendingUpload {
  source: UploadSource;
  items: UploadPreviewItem[];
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
  const [preparing, setPreparing] = useState(false);
  const [progress, setProgress] = useState(0);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [preview, setPreview] = useState<AssetImage | null>(null);
  const [pending, setPending] = useState<PendingUpload | null>(null);
  const [pendingError, setPendingError] = useState<string | null>(null);
  const [limits, setLimits] = useState({
    maxImages: DEFAULT_MAX_IMAGES,
    maxBytes: DEFAULT_MAX_BYTES,
  });
  const cameraInputRef = useRef<HTMLInputElement>(null);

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
    setPending(null);
    setPendingError(null);
    void load();
  }, [load]);

  useEffect(() => {
    if (!pending) return;
    const urls = pending.items.flatMap((item) => (item.previewUrl ? [item.previewUrl] : []));
    return () => {
      for (const url of urls) URL.revokeObjectURL(url);
    };
  }, [pending]);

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

  function validateSelection(files: File[], existingCount: number): string | null {
    if (files.length === 0) return 'Choose one or more images.';
    if (existingCount + files.length > limits.maxImages) {
      return `Each item can have up to ${limits.maxImages} images.`;
    }
    for (const file of files) {
      if (classifyImageType(imageTypeForFile(file)) === 'unsupported') {
        return `${file.name}: only JPG/JPEG, PNG, WebP and HEIC images are supported.`;
      }
      if (file.size === 0) return `${file.name}: the file is empty.`;
    }
    return null;
  }

  function validateFiles(files: File[], existingCount: number): string | null {
    if (files.length === 0) return 'Choose one or more images.';
    if (existingCount + files.length > limits.maxImages) {
      return `Each item can have up to ${limits.maxImages} images.`;
    }
    for (const file of files) {
      if (classifyImageType(file.type) !== 'supported') {
        return `${file.name}: only JPG/JPEG, PNG and WebP images are supported.`;
      }
      if (file.size > limits.maxBytes) {
        return `${file.name}: each image must be ${sizeLimitLabel(limits.maxBytes)} or smaller.`;
      }
      if (file.size === 0) return `${file.name}: the file is empty.`;
    }
    return null;
  }

  async function handleFiles(files: File[], source: UploadSource) {
    if (files.length === 0 || uploading || preparing) return;
    setNotice(null);
    setError(null);
    setPendingError(null);
    const selectionError = validateSelection(files, images?.length ?? 0);
    if (selectionError) {
      setError(selectionError);
      return;
    }
    setPreparing(true);
    const prepared: UploadPreviewItem[] = [];
    try {
      for (const file of files) {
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
      }
      const validation = validateFiles(
        prepared.map((item) => item.file),
        images?.length ?? 0,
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
      const uploaded = await api.uploadAssetImages(assetId, files, setProgress);
      setPending(null);
      setNotice(`${uploaded.length} ${uploaded.length === 1 ? 'image' : 'images'} uploaded.`);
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
  const busy = uploading || preparing;
  const hintId = `asset-images-hint-${assetId}`;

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
        Optional photos of this item. Up to {limits.maxImages} images, JPG/JPEG, PNG, WebP or
        HEIC, {sizeLimitLabel(limits.maxBytes)} maximum each. Large photos are resized to a 2048px
        long edge before upload and HEIC photos are converted to JPEG.
      </p>
      {notice && <Notice>{notice}</Notice>}
      {error && <ErrorNote message={error} />}
      {canEdit && remaining > 0 && (
        <CameraUploadActions
          pickerId={`asset-images-input-${assetId}`}
          cameraId={`asset-images-camera-${assetId}`}
          pickerAccept="image/jpeg,image/png,image/webp"
          multiple
          pickerLabel="Choose photos"
          pickerAriaLabel="Choose photos from device"
          busy={busy}
          busyLabel={preparing ? 'Preparing…' : 'Uploading…'}
          disabled={busy}
          hintId={hintId}
          hint={
            <>
              {remaining} {remaining === 1 ? 'image' : 'images'} remaining
            </>
          }
          onFiles={(files, source) => void handleFiles(files, source)}
          cameraInputRef={cameraInputRef}
        />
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

      <UploadPreviewSheet
        open={Boolean(pending)}
        title="Photo preview"
        lede={
          pending?.source === 'camera'
            ? 'Review this photo before uploading.'
            : pending && pending.items.length > 1
              ? 'Review the selected photos before uploading.'
              : 'Review this photo before uploading.'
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
