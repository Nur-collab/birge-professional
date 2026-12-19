import { describe, expect, test } from 'vitest';
import {
  MAX_MATCH_WINDOW,
  coordsFromCriteria,
  formatChipLabel,
  matchPageArgs,
  resolveHasNextPage,
} from './matchHelpers';
import { attachHasMore } from '../../utils/api/trips';
import { localDateStr } from '../../utils/date';

const t = (key) => key;

describe('matchHelpers', () => {
  test('formatChipLabel handles empty, today, and tomorrow', () => {
    expect(formatChipLabel(null, t, 'ru')).toBe('common.no_date');
    expect(formatChipLabel(localDateStr(), t, 'ru')).toBe('common.today');
    expect(formatChipLabel(localDateStr(1), t, 'ru')).toBe('common.tomorrow');
  });

  test('coordsFromCriteria returns null when no coords exist', () => {
    expect(coordsFromCriteria({ from: 'A', to: 'B' })).toBeNull();
    expect(coordsFromCriteria({ origin_lat: 42.87, origin_lng: 74.6 })).toEqual({
      origin_lat: 42.87,
      origin_lng: 74.6,
      dest_lat: undefined,
      dest_lng: undefined,
    });
  });

  test('resolveHasNextPage prefers explicit header over heuristic', () => {
    const page100 = Array.from({ length: 100 }, (_, i) => ({ id: i + 1 }));
    expect(resolveHasNextPage(attachHasMore(page100, false), page100, 0)).toBe(false);
    expect(resolveHasNextPage(attachHasMore([], true), [], 0)).toBe(true);
    expect(resolveHasNextPage(page100, page100, MAX_MATCH_WINDOW - 100)).toBe(false);
  });

  test('matchPageArgs includes default seats and pagination object', () => {
    const args = matchPageArgs(
      { id: 7 },
      { role: 'driver', from: 'Политех', to: 'Дордой', time: '08:30', date: '2026-12-20' },
      99,
      100,
    );
    expect(args[0]).toBe(7);
    expect(args[5]).toBe(3);
    expect(args[8]).toBe(99);
    expect(args[9]).toEqual({ limit: 100, offset: 100 });
  });
});
