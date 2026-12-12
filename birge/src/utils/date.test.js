import { describe, expect, it } from 'vitest';
import { diffBishkekDays, formatBishkekDate, localDateStr, parseBishkekDate } from './date';

describe('localDateStr', () => {
  it('returns a Bishkek ISO date', () => {
    expect(localDateStr()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('moves by whole days', () => {
    const today = new Date(`${localDateStr()}T00:00:00Z`);
    const tomorrow = new Date(today.getTime() + 86400000);

    expect(localDateStr(1)).toBe(tomorrow.toISOString().slice(0, 10));
    expect(localDateStr(-1)).not.toBe(localDateStr());
  });
});

describe('Bishkek date helpers', () => {
  it('parses YYYY-MM-DD at midnight UTC+6', () => {
    const dt = parseBishkekDate('2026-12-15');
    expect(dt).not.toBeNull();
    expect(dt?.toISOString()).toBe('2026-12-14T18:00:00.000Z');
  });

  it('formats calendar date in Asia/Bishkek regardless of runtime timezone', () => {
    const formatted = formatBishkekDate('2026-12-15', 'en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    });
    expect(formatted).toContain('Dec 15, 2026');
  });

  it('computes exact calendar day differences', () => {
    expect(diffBishkekDays('2026-12-20', '2026-12-15')).toBe(5);
    expect(diffBishkekDays('2026-12-15', '2026-12-15')).toBe(0);
    expect(diffBishkekDays('invalid', '2026-12-15')).toBeNull();
  });
});
