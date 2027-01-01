import React, { useState } from 'react';

/**
 * Determine whether a photo URL points to a real user-uploaded image rather than a legacy stub.
 * @param {string | null | undefined} photo
 * @returns {string | null}
 */
export function normalizeAvatarUrl(photo) {
  if (!photo || typeof photo !== 'string') return null;
  const trimmed = photo.trim();
  if (!trimmed || trimmed.includes('i.pravatar.cc')) return null;
  return trimmed;
}

/**
 * Extract single uppercase initial for avatar placeholder badges.
 * @param {string | null | undefined} name
 * @returns {string}
 */
export function avatarInitial(name) {
  const text = String(name || '').trim();
  if (!text) return 'B';
  const match = text.match(/[\p{L}\p{N}]/u);
  return (match ? match[0] : text.slice(0, 1)).toUpperCase() || 'B';
}

/**
 * Circular avatar that renders a real photo when valid or falls back to the user's initial.
 * @param {{
 *   photo?: string | null,
 *   name?: string | null,
 *   alt?: string,
 *   size?: number,
 *   className?: string,
 *   fallbackClassName?: string,
 *   style?: import('react').CSSProperties,
 * }} props
 */
export default function UserAvatar({
  photo = null,
  name = '',
  alt = '',
  size = 40,
  className = '',
  fallbackClassName = '',
  style = undefined,
}) {
  const validPhoto = normalizeAvatarUrl(photo);
  const [failedSrc, setFailedSrc] = useState(/** @type {string | null} */ (null));
  const showImage = Boolean(validPhoto && failedSrc !== validPhoto);

  if (showImage && validPhoto) {
    return (
      <img
        src={validPhoto}
        alt={alt || name || ''}
        className={className}
        style={{
          ...(size != null && !className ? { width: size, height: size, borderRadius: '50%', objectFit: 'cover' } : {}),
          ...style,
        }}
        onError={() => setFailedSrc(validPhoto)}
      />
    );
  }

  const fontSize = style?.fontSize || `${Math.max(12, Math.round(size * 0.42))}px`;

  return (
    <div
      className={`${className} user-avatar-fallback ${fallbackClassName}`.trim()}
      role="img"
      aria-label={alt || name || 'User'}
      style={{
        ...(size != null && !className ? { width: size, height: size, borderRadius: '50%' } : {}),
        ...style,
        fontSize,
      }}
    >
      {avatarInitial(name)}
    </div>
  );
}
