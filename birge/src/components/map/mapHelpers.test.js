import { describe, expect, test } from 'vitest';
import {
  approxDistanceM,
  buildPickupSignature,
  estimateOfflineRoute,
  geocodeOffline,
  toLngLat,
} from './mapHelpers';

describe('mapHelpers', () => {
  test('toLngLat swaps [lat, lng] to MapLibre [lng, lat]', () => {
    expect(toLngLat([42.8761, 74.6037])).toEqual([74.6037, 42.8761]);
  });

  test('geocodeOffline matches exact and partial aliases', () => {
    const index = [
      ['политех', [42.8467, 74.5872]],
      ['цум', [42.8757, 74.6131]],
    ];
    expect(geocodeOffline('Политех', index)).toEqual([42.8467, 74.5872]);
    expect(geocodeOffline('около ЦУМ центр', index)).toEqual([42.8757, 74.6131]);
    expect(geocodeOffline('неизвестная точка', index)).toBeNull();
    expect(geocodeOffline('', index)).toBeNull();
  });

  test('estimateOfflineRoute returns positive road km and eta', () => {
    const res = estimateOfflineRoute([42.824, 74.6305], [42.8757, 74.6131]);
    expect(res.source).toBe('offline_fallback');
    expect(res.distance_km).toBeGreaterThan(5);
    expect(res.eta_minutes).toBeGreaterThanOrEqual(3);
    expect(res.geometry).toHaveLength(2);
  });

  test('approxDistanceM computes short distances accurately', () => {
    expect(approxDistanceM(42.8761, 74.6037, 42.8761, 74.6037)).toBe(0);
    expect(approxDistanceM(42.8761, 74.6037, 42.8771, 74.6037)).toBeGreaterThan(100);
    expect(approxDistanceM(42.8761, 74.6037, 42.8771, 74.6037)).toBeLessThan(120);
  });

  test('buildPickupSignature changes when stop or passenger walk distance changes', () => {
    const sig1 = buildPickupSignature([
      { index: 1, lat: 42.87, lng: 74.6, passengers: [{ user_id: 2, walk_distance_m: 120 }] },
    ]);
    const sig2 = buildPickupSignature([
      { index: 1, lat: 42.87, lng: 74.6, passengers: [{ user_id: 2, walk_distance_m: 250 }] },
    ]);
    expect(sig1).not.toBe(sig2);
  });
});
