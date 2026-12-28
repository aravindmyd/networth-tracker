import { classifyImageType, imageTypeForFile } from './imageCapture.ts';

export interface ImageUploadLimits {
  maxImages: number;
  maxBytes: number;
}

export function sizeLimitLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(bytes % (1024 * 1024) === 0 ? 0 : 1)} MB`;
  }
  return `${Math.round(bytes / 1024)} KB`;
}

/** Validate the selected files before image preparation (HEIC/HEIF allowed). */
export function validateImageSelection(
  files: File[],
  existingCount: number,
  limits: ImageUploadLimits,
): string | null {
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

/** Validate prepared files before upload (HEIC must already be converted to JPEG). */
export function validatePreparedImageFiles(
  files: File[],
  existingCount: number,
  limits: ImageUploadLimits,
): string | null {
  if (files.length === 0) return 'Choose one or more images.';
  if (existingCount + files.length > limits.maxImages) {
    return `Each item can have up to ${limits.maxImages} images.`;
  }
  for (const file of files) {
    if (classifyImageType(imageTypeForFile(file)) !== 'supported') {
      return `${file.name}: only JPG/JPEG, PNG and WebP images are supported.`;
    }
    if (file.size > limits.maxBytes) {
      return `${file.name}: each image must be ${sizeLimitLabel(limits.maxBytes)} or smaller.`;
    }
    if (file.size === 0) return `${file.name}: the file is empty.`;
  }
  return null;
}
