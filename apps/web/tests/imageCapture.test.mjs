import test from 'node:test';
import assert from 'node:assert/strict';
import {
  classifyImageType,
  HEIC_CONVERSION_ERROR,
  needsReencode,
  normalizeImageType,
  outputDimensions,
  outputImageName,
  prepareImageForUpload,
  resolveImageOptions,
  shouldResize,
} from '../src/imageCapture.ts';

test('classifyImageType accepts JPEG, PNG, WebP and HEIC/HEIF types', () => {
  assert.equal(normalizeImageType(' Image/JPEG; charset=binary '), 'image/jpeg');
  assert.equal(classifyImageType('image/jpeg'), 'supported');
  assert.equal(classifyImageType('image/png'), 'supported');
  assert.equal(classifyImageType('image/webp'), 'supported');
  assert.equal(classifyImageType('image/heic'), 'heic');
  assert.equal(classifyImageType('IMAGE/HEIF; charset=binary'), 'heic');
  assert.equal(classifyImageType('image/heic-sequence'), 'heic');
  assert.equal(classifyImageType('image/gif'), 'unsupported');
  assert.equal(classifyImageType('image/svg+xml'), 'unsupported');
  assert.equal(classifyImageType('application/pdf'), 'unsupported');
  assert.equal(classifyImageType(''), 'unsupported');
});

test('outputDimensions scales landscape, portrait and square images to the max edge', () => {
  assert.deepEqual(outputDimensions(4000, 3000), { width: 2048, height: 1536 });
  assert.deepEqual(outputDimensions(3000, 4000), { width: 1536, height: 2048 });
  assert.deepEqual(outputDimensions(6000, 6000), { width: 2048, height: 2048 });
  assert.deepEqual(outputDimensions(4000, 1000, 1200), { width: 1200, height: 300 });
});

test('outputDimensions never upscales smaller images and keeps at least 1px', () => {
  assert.deepEqual(outputDimensions(800, 600), { width: 800, height: 600 });
  assert.deepEqual(outputDimensions(2048, 1000), { width: 2048, height: 1000 });
  assert.deepEqual(outputDimensions(4096, 1), { width: 2048, height: 1 });
  assert.throws(() => outputDimensions(0, 100), /positive numbers/);
  assert.throws(() => outputDimensions(100, Number.NaN), /positive numbers/);
  assert.throws(() => outputDimensions(100, 100, 0), /positive number/);
});

test('shouldResize and needsReencode reflect the long edge and HEIC conversion rules', () => {
  assert.equal(shouldResize(2048, 1536), false);
  assert.equal(shouldResize(2049, 1536), true);
  assert.equal(shouldResize(3000, 4000), true);
  assert.equal(shouldResize(1000, 1000, 500), true);
  assert.equal(needsReencode('supported', 1000, 1000), false);
  assert.equal(needsReencode('supported', 4096, 2048), true);
  assert.equal(needsReencode('heic', 1000, 1000), true);
  assert.equal(needsReencode('heic', 1000, 1000, 500), true);
});

test('resolveImageOptions applies defaults and clamps values', () => {
  assert.deepEqual(resolveImageOptions(), { maxEdge: 2048, quality: 0.85 });
  assert.deepEqual(resolveImageOptions({ maxEdge: 1600, quality: 0.7 }), {
    maxEdge: 1600,
    quality: 0.7,
  });
  assert.deepEqual(resolveImageOptions({ maxEdge: 0, quality: 5 }), {
    maxEdge: 2048,
    quality: 1,
  });
  assert.deepEqual(resolveImageOptions({ maxEdge: 1024.9, quality: 0.01 }), {
    maxEdge: 1024,
    quality: 0.1,
  });
});

test('outputImageName converts HEIC or other image names to a .jpg filename', () => {
  assert.equal(outputImageName('IMG_0001.HEIC'), 'IMG_0001.jpg');
  assert.equal(outputImageName('ring.png'), 'ring.jpg');
  assert.equal(outputImageName('scan.with.dots.jpeg'), 'scan.with.dots.jpg');
  assert.equal(outputImageName('photo'), 'photo.jpg');
  assert.equal(outputImageName('.heic'), 'photo.jpg');
  assert.equal(outputImageName('folder/path/necklace.webp'), 'necklace.jpg');
});

test('prepareImageForUpload rejects unsupported image types with a clear error', async () => {
  const file = new File([new Uint8Array([1, 2, 3, 4])], 'animation.gif', {
    type: 'image/gif',
  });
  await assert.rejects(
    () => prepareImageForUpload(file),
    /animation\.gif: only JPEG, PNG, WebP and HEIC images are supported\./,
  );
  const pdf = new File([new Uint8Array([37, 80, 68, 70])], 'receipt.pdf', {
    type: 'application/pdf',
  });
  await assert.rejects(() => prepareImageForUpload(pdf), /only JPEG, PNG, WebP and HEIC/);
});

test('prepareImageForUpload rejects empty image files before decoding', async () => {
  const file = new File([], 'empty.jpg', { type: 'image/jpeg' });
  await assert.rejects(() => prepareImageForUpload(file), /the file is empty/);
});

test('prepareImageForUpload explains how to handle undecodable HEIC photos', async () => {
  const previousBitmap = Object.getOwnPropertyDescriptor(globalThis, 'createImageBitmap');
  const previousImage = Object.getOwnPropertyDescriptor(globalThis, 'Image');
  Object.defineProperty(globalThis, 'createImageBitmap', {
    value: undefined,
    configurable: true,
    writable: true,
  });
  Object.defineProperty(globalThis, 'Image', {
    value: undefined,
    configurable: true,
    writable: true,
  });
  try {
    const file = new File([new Uint8Array([0, 0, 0, 24, 102, 116, 121, 112])], 'IMG_0001.HEIC', {
      type: 'image/heic',
    });
    await assert.rejects(
      () => prepareImageForUpload(file),
      (error) => error instanceof Error && error.message === HEIC_CONVERSION_ERROR,
    );
    assert.match(HEIC_CONVERSION_ERROR, /^HEIC photos need to be converted to JPEG before upload\./);
  } finally {
    if (previousBitmap) Object.defineProperty(globalThis, 'createImageBitmap', previousBitmap);
    else delete globalThis.createImageBitmap;
    if (previousImage) Object.defineProperty(globalThis, 'Image', previousImage);
    else delete globalThis.Image;
  }
});
