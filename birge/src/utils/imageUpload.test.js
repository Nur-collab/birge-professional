import { describe, expect, test, vi, afterEach } from 'vitest';
import { isAllowedUploadImage, prepareUploadImage } from './imageUpload';

describe('imageUpload', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  test('allows only JPEG, PNG, and WebP MIME types', () => {
    expect(isAllowedUploadImage(new File(['a'], 'a.jpg', { type: 'image/jpeg' }))).toBe(true);
    expect(isAllowedUploadImage(new File(['a'], 'a.png', { type: 'image/png' }))).toBe(true);
    expect(isAllowedUploadImage(new File(['a'], 'a.webp', { type: 'image/webp' }))).toBe(true);
    expect(isAllowedUploadImage(new File(['<svg/>'], 'a.svg', { type: 'image/svg+xml' }))).toBe(false);
    expect(isAllowedUploadImage(new File(['GIF89a'], 'a.gif', { type: 'image/gif' }))).toBe(false);
    expect(isAllowedUploadImage(null)).toBe(false);
  });

  test('returns canvas-reencoded file even when output blob is larger than original to strip EXIF', async () => {
    const origCreateElement = document.createElement.bind(document);
    const fakeBlob = new Blob([new Uint8Array(64)], { type: 'image/jpeg' });
    const fakeCtx = { drawImage: vi.fn() };
    vi.spyOn(document, 'createElement').mockImplementation((tag) => {
      if (tag === 'canvas') {
        const canvas = origCreateElement('canvas');
        Object.defineProperty(canvas, 'getContext', { value: () => fakeCtx });
        Object.defineProperty(canvas, 'toBlob', { value: (cb) => cb(fakeBlob) });
        return canvas;
      }
      return origCreateElement(tag);
    });
    const origCreateImageBitmap = globalThis.createImageBitmap;
    globalThis.createImageBitmap = vi.fn().mockResolvedValue({
      width: 100,
      height: 100,
      close: vi.fn(),
    });

    try {
      const tinyWithExif = new File([new Uint8Array(12)], 'shot.jpg', { type: 'image/jpeg' });
      const prepared = await prepareUploadImage(tinyWithExif);
      expect(prepared).not.toBe(tinyWithExif);
      expect(prepared.size).toBe(64);
      expect(prepared.type).toBe('image/jpeg');
    } finally {
      globalThis.createImageBitmap = origCreateImageBitmap;
    }
  });
});
