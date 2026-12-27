import test from 'node:test';
import assert from 'node:assert/strict';
import {
  sizeLimitLabel,
  validateImageSelection,
  validatePreparedImageFiles,
} from '../src/assetImageValidation.ts';
import {
  classifyImageType,
  HEIC_CONVERSION_ERROR,
  imageTypeForFile,
  needsReencode,
  normalizeImageType,
  outputDimensions,
  outputImageName,
  prepareImageForUpload,
  resolveImageOptions,
  shouldResize,
} from '../src/imageCapture.ts';

async function withGlobal(name, value, run) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, {
    value,
    configurable: true,
    writable: true,
  });
  try {
    return await run();
  } finally {
    if (previous) Object.defineProperty(globalThis, name, previous);
    else delete globalThis[name];
  }
}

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

test('asset image validation accepts empty-MIME JPEG, PNG and WebP before and after preparation', () => {
  const limits = { maxImages: 5, maxBytes: 5 * 1024 * 1024 };
  for (const name of ['ring.jpg', 'ring.png', 'necklace.webp']) {
    const file = new File([new Uint8Array([1, 2, 3, 4])], name, { type: '' });
    assert.equal(validateImageSelection([file], 0, limits), null, name);
    assert.equal(validatePreparedImageFiles([file], 0, limits), null, name);
  }
});

test('asset image validation normalizes type parameters and enforces limits', () => {
  const limits = { maxImages: 2, maxBytes: 4096 };
  const upper = new File([new Uint8Array([1, 2, 3])], 'photo.jpg', {
    type: ' IMAGE/JPEG; charset=binary ',
  });
  assert.equal(validateImageSelection([upper], 0, limits), null);
  assert.equal(validatePreparedImageFiles([upper], 0, limits), null);

  const heic = new File([new Uint8Array([1, 2, 3])], 'IMG_0001.HEIC', { type: '' });
  assert.equal(validateImageSelection([heic], 0, limits), null);
  assert.match(
    validatePreparedImageFiles([heic], 0, limits) ?? '',
    /only JPG\/JPEG, PNG and WebP images are supported/,
  );

  const gif = new File([new Uint8Array([1, 2, 3])], 'anim.gif', { type: 'image/gif' });
  assert.match(
    validateImageSelection([gif], 0, limits) ?? '',
    /only JPG\/JPEG, PNG, WebP and HEIC images are supported/,
  );

  const big = new File([new Uint8Array(8192)], 'big.png', { type: 'image/png' });
  assert.match(
    validatePreparedImageFiles([big], 0, limits) ?? '',
    /each image must be 4 KB or smaller/,
  );
  assert.equal(sizeLimitLabel(5 * 1024 * 1024), '5 MB');
  assert.equal(validateImageSelection([upper, upper, upper], 0, limits), 'Each item can have up to 2 images.');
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

test('imageTypeForFile falls back to image extensions when the declared MIME type is empty', () => {
  assert.equal(imageTypeForFile({ name: 'IMG_0001.HEIC', type: '' }), 'image/heic');
  assert.equal(imageTypeForFile({ name: 'photo.heif', type: '' }), 'image/heif');
  assert.equal(imageTypeForFile({ name: 'ring.JPG', type: '' }), 'image/jpeg');
  assert.equal(imageTypeForFile({ name: 'scan.png', type: 'IMAGE/PNG' }), 'image/png');
  assert.equal(imageTypeForFile({ name: 'receipt.pdf', type: '' }), '');
  assert.equal(imageTypeForFile({ name: 'note.txt', type: 'text/plain' }), 'text/plain');
});

test('prepareImageForUpload rejects unsupported image types with a clear error', async () => {
  const file = new File([new Uint8Array([1, 2, 3, 4])], 'animation.gif', {
    type: 'image/gif',
  });
  await assert.rejects(
    () => prepareImageForUpload(file),
    /animation\.gif: only JPG\/JPEG, PNG, WebP and HEIC images are supported\./,
  );
  const pdf = new File([new Uint8Array([37, 80, 68, 70])], 'receipt.pdf', {
    type: 'application/pdf',
  });
  await assert.rejects(() => prepareImageForUpload(pdf), /only JPG\/JPEG, PNG, WebP and HEIC/);
});

test('prepareImageForUpload rejects empty image files before decoding', async () => {
  const file = new File([], 'empty.jpg', { type: 'image/jpeg' });
  await assert.rejects(() => prepareImageForUpload(file), /the file is empty/);
});

test('prepareImageForUpload returns small JPEG, PNG and WebP files unchanged', async () => {
  const cases = [
    ['photo.jpg', 'image/jpeg', 1200, 800],
    ['photo.png', 'image/png', 800, 1200],
    ['photo.webp', 'image/webp', 2048, 2048],
  ];
  for (const [name, type, width, height] of cases) {
    const bytes = new Uint8Array([1, 2, 3, 4, 5]);
    const file = new File([bytes], name, { type });
    let closed = false;
    await withGlobal(
      'createImageBitmap',
      async (input, options) => {
        assert.equal(input, file);
        assert.equal(options?.imageOrientation, 'from-image');
        return {
          width,
          height,
          close() {
            closed = true;
          },
        };
      },
      async () => {
        const result = await prepareImageForUpload(file);
        assert.equal(result.file, file);
        assert.equal(result.file.type, type);
        assert.equal(result.originalBytes, bytes.length);
        assert.equal(result.bytes, bytes.length);
        assert.equal(result.wasResized, false);
        assert.equal(result.wasConverted, false);
      },
    );
    assert.equal(closed, true);
  }
});

test('prepareImageForUpload resizes large images to JPEG at quality 0.85', async () => {
  const file = new File([new Uint8Array(5000).fill(7)], 'necklace.png', {
    type: 'image/png',
  });
  const calls = { toBlob: [], drawImage: [], canvas: null, closed: false };
  const context = {
    fillStyle: '',
    fillRect() {},
    drawImage(...args) {
      calls.drawImage.push(args);
    },
  };
  const fakeCanvas = {
    width: 0,
    height: 0,
    getContext(kind) {
      assert.equal(kind, '2d');
      return context;
    },
    toBlob(callback, type, quality) {
      calls.toBlob.push({ type, quality });
      callback(new Blob([new Uint8Array(2048).fill(1)], { type: 'image/jpeg' }));
    },
  };
  const fakeDocument = {
    createElement(tag) {
      assert.equal(tag, 'canvas');
      calls.canvas = fakeCanvas;
      return fakeCanvas;
    },
  };

  await withGlobal('document', fakeDocument, async () =>
    withGlobal(
      'createImageBitmap',
      async (input, options) => {
        assert.equal(input, file);
        assert.equal(options?.imageOrientation, 'from-image');
        return {
          width: 4000,
          height: 3000,
          close() {
            calls.closed = true;
          },
        };
      },
      async () => {
        const result = await prepareImageForUpload(file);
        assert.equal(calls.canvas.width, 2048);
        assert.equal(calls.canvas.height, 1536);
        assert.deepEqual(calls.toBlob, [{ type: 'image/jpeg', quality: 0.85 }]);
        assert.equal(calls.drawImage.length, 1);
        assert.deepEqual(calls.drawImage[0].slice(1), [0, 0, 2048, 1536]);
        assert.equal(result.file.name, 'necklace.jpg');
        assert.equal(result.file.type, 'image/jpeg');
        assert.equal(result.originalBytes, 5000);
        assert.equal(result.bytes, 2048);
        assert.equal(result.wasResized, true);
        assert.equal(result.wasConverted, true);
      },
    ),
  );
  assert.equal(calls.closed, true);
});

test('prepareImageForUpload converts an HEIC with empty MIME to JPEG without resizing', async () => {
  const file = new File([new Uint8Array([0, 0, 0, 24, 102, 116, 121, 112])], 'IMG_0002.HEIC', {
    type: '',
  });
  const calls = { toBlob: [], canvas: null, closed: false };
  const fakeCanvas = {
    width: 0,
    height: 0,
    getContext() {
      return {
        fillStyle: '',
        fillRect() {},
        drawImage() {},
      };
    },
    toBlob(callback, type, quality) {
      calls.toBlob.push({ type, quality });
      callback(new Blob([new Uint8Array(1024).fill(2)], { type: 'image/jpeg' }));
    },
  };
  await withGlobal(
    'document',
    {
      createElement() {
        calls.canvas = fakeCanvas;
        return fakeCanvas;
      },
    },
    async () =>
      withGlobal(
        'createImageBitmap',
        async () => ({
          width: 1200,
          height: 800,
          close() {
            calls.closed = true;
          },
        }),
        async () => {
          const result = await prepareImageForUpload(file);
          assert.equal(calls.canvas.width, 1200);
          assert.equal(calls.canvas.height, 800);
          assert.deepEqual(calls.toBlob, [{ type: 'image/jpeg', quality: 0.85 }]);
          assert.equal(result.file.name, 'IMG_0002.jpg');
          assert.equal(result.file.type, 'image/jpeg');
          assert.equal(result.wasResized, false);
          assert.equal(result.wasConverted, true);
        },
      ),
  );
  assert.equal(calls.closed, true);
});

test('prepareImageForUpload explains how to handle undecodable HEIC photos', async () => {
  await withGlobal(
    'createImageBitmap',
    undefined,
    async () =>
      withGlobal('Image', undefined, async () => {
        const file = new File(
          [new Uint8Array([0, 0, 0, 24, 102, 116, 121, 112])],
          'IMG_0001.HEIC',
          { type: 'image/heic' },
        );
        await assert.rejects(
          () => prepareImageForUpload(file),
          (error) => error instanceof Error && error.message === HEIC_CONVERSION_ERROR,
        );
        assert.match(
          HEIC_CONVERSION_ERROR,
          /^HEIC photos need to be converted to JPEG before upload\./,
        );
      }),
  );
});
