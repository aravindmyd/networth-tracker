export const DEFAULT_MAX_EDGE = 2048;
export const DEFAULT_JPEG_QUALITY = 0.85;

export const SUPPORTED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'] as const;
export const HEIC_IMAGE_TYPES = [
  'image/heic',
  'image/heif',
  'image/heic-sequence',
  'image/heif-sequence',
] as const;

export const HEIC_CONVERSION_ERROR =
  'HEIC photos need to be converted to JPEG before upload. Set your phone camera to Most Compatible or export the photo as JPEG.';

export type ImageTypeKind = 'supported' | 'heic' | 'unsupported';

export interface PrepareImageOptions {
  maxEdge?: number;
  quality?: number;
}

export interface ResolvedImageOptions {
  maxEdge: number;
  quality: number;
}

export interface PreparedImage {
  file: File;
  originalBytes: number;
  bytes: number;
  wasResized: boolean;
  wasConverted: boolean;
}

interface DecodedImage {
  source: CanvasImageSource;
  width: number;
  height: number;
  release: () => void;
}

export function normalizeImageType(type: string): string {
  return type.split(';', 1)[0].trim().toLowerCase();
}

export function classifyImageType(type: string): ImageTypeKind {
  const normalized = normalizeImageType(type);
  if ((SUPPORTED_IMAGE_TYPES as readonly string[]).includes(normalized)) return 'supported';
  if ((HEIC_IMAGE_TYPES as readonly string[]).includes(normalized)) return 'heic';
  return 'unsupported';
}

const IMAGE_EXTENSION_TYPES: Record<string, string> = {
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.heic': 'image/heic',
  '.heif': 'image/heif',
};

/** Resolve an image MIME type from the declared type, falling back to the filename extension. */
export function imageTypeForFile(file: { name: string; type: string }): string {
  const declared = normalizeImageType(file.type);
  if (declared) return declared;
  const lower = file.name.trim().toLowerCase();
  const match = Object.entries(IMAGE_EXTENSION_TYPES).find(([extension]) =>
    lower.endsWith(extension),
  );
  return match ? match[1] : '';
}

function assertPositiveDimensions(width: number, height: number): void {
  if (
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    throw new Error('Image dimensions must be positive numbers.');
  }
}

export function resolveImageOptions(opts: PrepareImageOptions = {}): ResolvedImageOptions {
  const maxEdge =
    opts.maxEdge !== undefined && Number.isFinite(opts.maxEdge) && opts.maxEdge >= 1
      ? Math.floor(opts.maxEdge)
      : DEFAULT_MAX_EDGE;
  const quality =
    opts.quality !== undefined && Number.isFinite(opts.quality)
      ? Math.min(1, Math.max(0.1, opts.quality))
      : DEFAULT_JPEG_QUALITY;
  return { maxEdge, quality };
}

/** Return the canvas dimensions that keep the long edge within `maxEdge`, never upscaling. */
export function outputDimensions(
  width: number,
  height: number,
  maxEdge: number = DEFAULT_MAX_EDGE,
): { width: number; height: number } {
  assertPositiveDimensions(width, height);
  if (!Number.isFinite(maxEdge) || maxEdge < 1) {
    throw new Error('Maximum edge must be a positive number.');
  }
  const roundedWidth = Math.max(1, Math.round(width));
  const roundedHeight = Math.max(1, Math.round(height));
  const longEdge = Math.max(roundedWidth, roundedHeight);
  if (longEdge <= maxEdge) {
    return { width: roundedWidth, height: roundedHeight };
  }
  const scale = maxEdge / longEdge;
  return {
    width: Math.max(1, Math.round(roundedWidth * scale)),
    height: Math.max(1, Math.round(roundedHeight * scale)),
  };
}

export function shouldResize(
  width: number,
  height: number,
  maxEdge: number = DEFAULT_MAX_EDGE,
): boolean {
  assertPositiveDimensions(width, height);
  if (!Number.isFinite(maxEdge) || maxEdge < 1) {
    throw new Error('Maximum edge must be a positive number.');
  }
  return Math.max(width, height) > maxEdge;
}

export function needsReencode(
  kind: ImageTypeKind,
  width: number,
  height: number,
  maxEdge: number = DEFAULT_MAX_EDGE,
): boolean {
  return kind === 'heic' || shouldResize(width, height, maxEdge);
}

export function outputImageName(name: string): string {
  const leaf = name.replace(/\\/g, '/').split('/').pop()?.trim() ?? '';
  const withoutExtension = leaf.replace(/\.[^./]+$/, '').trim();
  return `${withoutExtension || 'photo'}.jpg`;
}

// EXIF orientation: createImageBitmap is requested with imageOrientation: 'from-image' so
// rotated phone photos are drawn upright where the browser supports it. The
// HTMLImageElement fallback relies on the browser's default image-orientation handling.
// Older browsers may ignore EXIF rotation, so orientation needs real-device verification.
async function decodeWithBitmap(file: File): Promise<DecodedImage> {
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch (firstError) {
    try {
      // Some browsers reject the options object even though createImageBitmap itself works.
      bitmap = await createImageBitmap(file);
    } catch {
      throw firstError;
    }
  }
  return {
    source: bitmap,
    width: bitmap.width,
    height: bitmap.height,
    release: () => bitmap.close(),
  };
}

async function decodeWithImageElement(file: File): Promise<DecodedImage> {
  const url = URL.createObjectURL(file);
  try {
    const image = await new Promise<HTMLImageElement>((resolve, reject) => {
      const element = new Image();
      element.style.setProperty('image-orientation', 'from-image');
      element.onload = () => resolve(element);
      element.onerror = () => reject(new Error('Image decode failed.'));
      element.src = url;
    });
    return {
      source: image,
      width: image.naturalWidth,
      height: image.naturalHeight,
      release: () => URL.revokeObjectURL(url),
    };
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

async function decodeImage(file: File): Promise<DecodedImage> {
  if (typeof createImageBitmap === 'function') {
    try {
      return await decodeWithBitmap(file);
    } catch {
      // Try the HTMLImageElement path below before reporting a decode failure.
    }
  }
  if (
    typeof Image === 'function' &&
    typeof URL !== 'undefined' &&
    typeof URL.createObjectURL === 'function'
  ) {
    try {
      return await decodeWithImageElement(file);
    } catch {
      // Fall through to the generic decode error below.
    }
  }
  throw new Error('Image decoding is not supported in this browser.');
}

function renderJpeg(
  source: CanvasImageSource,
  width: number,
  height: number,
  quality: number,
): Promise<Blob> {
  if (typeof document === 'undefined') {
    return Promise.reject(new Error('Image resizing is not supported in this browser.'));
  }
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (!context) {
    return Promise.reject(new Error('Could not prepare this image for upload.'));
  }
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, width, height);
  context.drawImage(source, 0, 0, width, height);
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (blob) resolve(blob);
        else reject(new Error('Could not compress this image for upload.'));
      },
      'image/jpeg',
      quality,
    );
  });
}

/**
 * Prepare a selected or captured photo for upload. Supported JPEG/PNG/WebP files within the
 * long-edge limit are returned unchanged. Larger images are resized and encoded as JPEG.
 * HEIC/HEIF files are decoded and converted to JPEG when the browser can read them; when
 * decoding is unavailable or fails, a clear conversion error is thrown.
 */
export async function prepareImageForUpload(
  file: File,
  opts: PrepareImageOptions = {},
): Promise<PreparedImage> {
  const { maxEdge, quality } = resolveImageOptions(opts);
  const originalType = imageTypeForFile(file);
  const kind = classifyImageType(originalType);
  if (kind === 'unsupported') {
    throw new Error(
      `${file.name || 'Image'}: only JPG/JPEG, PNG, WebP and HEIC images are supported.`,
    );
  }
  if (file.size === 0) {
    throw new Error(`${file.name || 'Image'}: the file is empty.`);
  }

  let decoded: DecodedImage;
  try {
    decoded = await decodeImage(file);
  } catch {
    if (kind === 'heic') throw new Error(HEIC_CONVERSION_ERROR);
    throw new Error(`${file.name || 'Image'}: could not read this image.`);
  }

  try {
    const size = outputDimensions(decoded.width, decoded.height, maxEdge);
    const resized = shouldResize(decoded.width, decoded.height, maxEdge);
    const reencode = needsReencode(kind, decoded.width, decoded.height, maxEdge);
    if (!reencode) {
      return {
        file,
        originalBytes: file.size,
        bytes: file.size,
        wasResized: false,
        wasConverted: false,
      };
    }
    const blob = await renderJpeg(decoded.source, size.width, size.height, quality);
    const output = new File([blob], outputImageName(file.name), {
      type: 'image/jpeg',
      lastModified: file.lastModified,
    });
    const normalizedOriginal = normalizeImageType(originalType);
    const wasConverted = normalizedOriginal !== 'image/jpeg';
    return {
      file: output,
      originalBytes: file.size,
      bytes: output.size,
      wasResized: resized,
      wasConverted,
    };
  } finally {
    decoded.release();
  }
}
