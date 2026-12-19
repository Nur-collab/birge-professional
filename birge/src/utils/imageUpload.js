const ALLOWED_IMAGE_MIME_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

/** @param {File | null | undefined} file */
export function isAllowedUploadImage(file) {
  return Boolean(file && ALLOWED_IMAGE_MIME_TYPES.has(file.type));
}

function replaceExtension(filename, nextExt) {
  const cleanName = String(filename || 'photo').trim() || 'photo';
  const dotIdx = cleanName.lastIndexOf('.');
  const base = dotIdx > 0 ? cleanName.slice(0, dotIdx) : cleanName;
  return `${base}.${nextExt}`;
}

function loadBitmapOrImage(file) {
  return new Promise((resolve, reject) => {
    if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function' || typeof Image === 'undefined') {
      reject(new Error('Image API unavailable'));
      return;
    }

    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(objectUrl);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error('Failed to decode image'));
    };
    img.src = objectUrl;
  });
}

/**
 * Re-encodes JPEG/PNG/WebP photos through an offscreen canvas so browser uploads
 * automatically drop EXIF GPS/device metadata and resize oversized camera shots.
 * Falls back cleanly to the original File in headless/test environments.
 */
export async function prepareUploadImage(file, { maxEdge = 1280, quality = 0.85 } = {}) {
  if (!file || typeof document === 'undefined' || !ALLOWED_IMAGE_MIME_TYPES.has(file.type)) {
    return file;
  }

  let canvas;
  try {
    canvas = document.createElement('canvas');
    if (typeof canvas.getContext !== 'function' || typeof canvas.toBlob !== 'function') {
      return file;
    }
  } catch (_) {
    return file;
  }

  const ctx = canvas.getContext('2d');
  if (!ctx) {
    return file;
  }

  let bitmap = null;
  try {
    let width = 0;
    let height = 0;
    let source = null;

    if (typeof createImageBitmap === 'function') {
      bitmap = await createImageBitmap(file);
      width = bitmap.width;
      height = bitmap.height;
      source = bitmap;
    } else {
      const img = await loadBitmapOrImage(file);
      width = img.naturalWidth || img.width;
      height = img.naturalHeight || img.height;
      source = img;
    }

    if (!width || !height || !source) {
      return file;
    }

    const scale = Math.min(1, maxEdge / Math.max(width, height));
    const targetWidth = Math.max(1, Math.round(width * scale));
    const targetHeight = Math.max(1, Math.round(height * scale));
    canvas.width = targetWidth;
    canvas.height = targetHeight;
    ctx.drawImage(source, 0, 0, targetWidth, targetHeight);

    const outputMime = file.type === 'image/png' ? 'image/png' : 'image/jpeg';
    const outputExt = outputMime === 'image/png' ? 'png' : 'jpg';

    const blob = await new Promise((resolve) => {
      canvas.toBlob((result) => resolve(result), outputMime, quality);
    });

    // Always return the canvas-reencoded blob when available so EXIF/GPS metadata
    // is never preserved merely because re-encoding increased byte size.
    if (!blob) {
      return file;
    }

    return new File([blob], replaceExtension(file.name, outputExt), {
      type: outputMime,
      lastModified: Date.now(),
    });
  } catch (_) {
    return file;
  } finally {
    if (bitmap && typeof bitmap.close === 'function') {
      bitmap.close();
    }
  }
}
