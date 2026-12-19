import { describe, expect, test } from 'vitest';
import { formatUserRating } from './rating';
import { getCarColorHex } from './carColors';
import { defaultBishkekTimeStr } from './date';

describe('formatUserRating', () => {
  test('returns null when reviewsCount is 0 even if backend stored default 5.0', () => {
    expect(formatUserRating(5.0, 0)).toBeNull();
    expect(formatUserRating(4.8, 0)).toBeNull();
  });

  test('returns null when rating is missing, zero, or invalid', () => {
    expect(formatUserRating(null)).toBeNull();
    expect(formatUserRating(undefined)).toBeNull();
    expect(formatUserRating('')).toBeNull();
    expect(formatUserRating(0)).toBeNull();
    expect(formatUserRating(NaN)).toBeNull();
  });

  test('formats valid positive ratings to one decimal place', () => {
    expect(formatUserRating(4.76, 3)).toBe('4.8');
    expect(formatUserRating(5, 1)).toBe('5.0');
    expect(formatUserRating('4.2')).toBe('4.2');
  });
});

describe('getCarColorHex', () => {
  test('resolves RU, KY, and EN color labels', () => {
    expect(getCarColorHex('Белый')).toBe('#f8fafc');
    expect(getCarColorHex('ак')).toBe('#f8fafc');
    expect(getCarColorHex('кара')).toBe('#1f2937');
    expect(getCarColorHex('көк')).toBe('#3b82f6');
    expect(getCarColorHex('Silver')).toBe('#cbd5e1');
    expect(getCarColorHex('тёмно-синий')).toBe('#1e3a8a');
  });

  test('falls back to neutral gray for unknown values', () => {
    expect(getCarColorHex('')).toBe('#9ca3af');
    expect(getCarColorHex('хамелеон')).toBe('#9ca3af');
  });
});

describe('defaultBishkekTimeStr', () => {
  test('returns valid 24h HH:MM rounded to 15-minute slot', () => {
    const value = defaultBishkekTimeStr(15);
    expect(value).toMatch(/^([01]\d|2[0-3]):(00|15|30|45)$/);
  });
});
